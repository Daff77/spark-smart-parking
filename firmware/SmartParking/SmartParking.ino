#include <ArduinoJson.h>
#include <ESP32Servo.h>
#include <HTTPClient.h>
#include <LiquidCrystal_I2C.h>
#include <NetworkClientSecure.h>
#include <Preferences.h>
#include <WiFi.h>
#include <Wire.h>
#include <time.h>

#include "parking_config.h"
#include "secrets.h"

enum Direction : uint8_t { Idle, Enter, Exit };
constexpr size_t QUEUE_SIZE = 32;
constexpr uint32_t JOURNAL_FORMAT = 1;

struct VehicleEvent {
  uint32_t sequence;
  int64_t timestamp;
  uint8_t available;
  Direction direction;
};

struct Journal {
  uint32_t format;
  uint32_t boot;
  uint32_t sequence;
  uint8_t available;
  uint8_t head;
  uint8_t count;
  bool paired;
  bool interrupted;
  bool fault;
  VehicleEvent events[QUEUE_SIZE];
};

class Sensor {
 public:
  explicit Sensor(uint8_t pin) : pin(pin) {}

  void begin() {
    pinMode(pin, INPUT_PULLUP);
    raw = stable = digitalRead(pin) == LOW;
    changedAt = millis();
  }

  bool update(uint32_t now) {
    const bool current = digitalRead(pin) == LOW;
    if (current != raw) {
      raw = current;
      changedAt = now;
    }
    if (raw != stable && now - changedAt >= DEBOUNCE_MS) {
      stable = raw;
    }
    if (!raw && now - changedAt >= IR_REARM_MS) armed = true;
    if (!armed || !raw || !stable) return false;
    armed = false;
    return true;
  }

  bool active() const { return stable; }
  bool rawLow() const { return raw; }

 private:
  uint8_t pin;
  bool raw = false;
  bool stable = false;
  bool armed = false;
  uint32_t changedAt = 0;
};

Preferences preferences;
Journal journal{};
SemaphoreHandle_t journalLock;
TaskHandle_t networkTaskHandle = nullptr;
Servo entryServo;
Servo exitServo;
LiquidCrystal_I2C* lcd = nullptr;
uint8_t lcdAddress = LCD_ADDRESS;
Sensor entry(IR_IN), departure(IR_OUT);
Direction activeCycle = Idle;
Direction waiting = Idle;
uint32_t openedAt = 0;
uint32_t revision = 0;
bool displayFull = false;
bool lcdReady = false;
uint32_t lastLcdProbe = 0;
String lastLine1, lastLine2;

void notifyNetwork() {
  if (networkTaskHandle != nullptr) {
    xTaskNotifyGive(networkTaskHandle);
  }
}

bool saveJournal() {
  if (preferences.putBytes("journal", &journal, sizeof(journal)) == sizeof(journal)) {
    return true;
  }
  journal.fault = true;
  Serial.println("Gagal menyimpan jurnal NVS");
  return false;
}

int64_t eventTime() {
  const time_t now = time(nullptr);
  return now >= 1704067200 ? now : 0;
}

String timestampJson(int64_t seconds) {
  if (seconds == 0) return "null";
  const time_t value = static_cast<time_t>(seconds);
  tm utc{};
  gmtime_r(&value, &utc);
  char text[24];
  strftime(text, sizeof(text), "%Y-%m-%dT%H:%M:%SZ", &utc);
  return String("\"") + text + "\"";
}

String payload(const char* type, uint32_t sequence, uint8_t available,
               bool open, int64_t timestamp) {
  return String("{\"type\":\"") + type + "\",\"device_id\":\"" + DEVICE_ID +
         "\",\"event_seq\":" + sequence + ",\"available\":" + available +
         ",\"gate\":\"" + (open ? "Open" : "Closed") +
         "\",\"occurred_at\":" + timestampJson(timestamp);
}

class DeviceApi {
 public:
  DeviceApi() {
    client.setCACert(SERVER_CA_PEM);
    client.setHandshakeTimeout(4);
    http.setReuse(true);
    http.setFollowRedirects(HTTPC_DISABLE_FOLLOW_REDIRECTS);
    http.setConnectTimeout(1500);
    http.setTimeout(3000);
  }

  void resetConnection() {
    http.setReuse(false);
    http.end();
    client.stop();
    http.setReuse(true);
  }

  int postEvent(const String& body) {
    if (!refreshToken()) return -1;
    int code = sendPost("/event", body, true, nullptr);
    if (code < 0) {
      resetConnection();
      code = sendPost("/event", body, true, nullptr);
    }
    if (code == 401) {
      token = "";
      if (refreshToken()) {
        code = sendPost("/event", body, true, nullptr);
      }
    }
    return code;
  }

 private:
  NetworkClientSecure client;
  HTTPClient http;
  String token;
  uint32_t issuedAt = 0;
  uint32_t renewAfterMs = 0;
  uint32_t lastTokenAttempt = 0;
  bool attempted = false;

  int sendPost(const char* path, const String& body, bool withAuth, String* responseOut) {
    const String origin = SERVER_ORIGIN;
    if (!origin.startsWith("https://") || !eventTime()) return -1;
    if (!http.begin(client, origin + path)) return -1;
    http.addHeader("Content-Type", "application/json");
    if (withAuth) {
      http.addHeader("Authorization", String("Bearer ") + token);
    }
    const int code = http.POST(body);
    if (code > 0) {
      if (responseOut) *responseOut = http.getString();
      else if (code == 409) {
        Serial.printf("[Flask] Konflik event: %s\n", http.getString().substring(0, 220).c_str());
      } else http.getString();
    }
    http.end();
    return code;
  }

  bool refreshToken() {
    const uint32_t now = millis();
    if (!token.isEmpty() && now - issuedAt < renewAfterMs) return true;
    if (!eventTime() || (attempted && now - lastTokenAttempt < 5000)) return false;
    lastTokenAttempt = now;
    attempted = true;
    JsonDocument request;
    request["device_id"] = DEVICE_ID;
    request["provisioning_secret"] = DEVICE_PROVISIONING_SECRET;
    String body;
    serializeJson(request, body);
    String reply;
    int code = sendPost("/device/token", body, false, &reply);
    if (code < 0) {
      resetConnection();
      code = sendPost("/device/token", body, false, &reply);
    }
    if (code != 200) {
      Serial.printf("Token perangkat HTTP %d\n", code);
      return false;
    }
    JsonDocument response;
    const auto parseError = deserializeJson(response, reply);
    const char* accessToken = response["access_token"] | "";
    const unsigned expiresIn = response["expires_in"] | 0U;
    if (parseError || !*accessToken || expiresIn < 60 || expiresIn > 3600) {
      Serial.println("Respons token perangkat tidak valid");
      return false;
    }
    token = accessToken;
    issuedAt = now;
    renewAfterMs = (expiresIn - 30) * 1000UL;
    return true;
  }
};

void networkTask(void*) {
  DeviceApi api;
  uint32_t heartbeatSequence = 0;
  uint32_t lastHeartbeat = 0;
  uint32_t sentRevision = UINT32_MAX;
  uint32_t lastReconnect = millis();
  uint32_t lastAttempt = 0;
  uint8_t attempts = 0;
  bool connected = false;
  bool clockReady = false;
  bool conflict = false;
  while (true) {
    ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(50));
    const uint32_t now = millis();
    if (WiFi.status() != WL_CONNECTED) {
      if (connected) {
        Serial.println("[WiFi] Koneksi terputus");
        api.resetConnection();
      }
      connected = false;
      clockReady = false;
      if (now - lastReconnect >= 5000) {
        lastReconnect = now;
        Serial.printf("[WiFi] Menyambung ulang, status=%d\n", WiFi.status());
        WiFi.reconnect();
      }
      continue;
    }
    xSemaphoreTake(journalLock, portMAX_DELAY);
    const Journal state = journal;
    const uint32_t currentRevision = revision;
    const Direction cycle = activeCycle;
    const bool open = cycle != Idle;
    xSemaphoreGive(journalLock);

    if (!connected) {
      Serial.printf("[WiFi] Terhubung, IP=%s RSSI=%ld dBm\n",
                    WiFi.localIP().toString().c_str(), static_cast<long>(WiFi.RSSI()));
      if (!eventTime()) Serial.println("[TLS] Menunggu sinkronisasi jam NTP");
    }
    connected = true;
    if (!eventTime()) continue;
    const bool firstContact = !clockReady;
    if (firstContact) Serial.println("[TLS] Jam sinkron, menghubungi Flask");
    clockReady = true;

    if (state.count > 0 && !conflict && state.paired) {
      const uint32_t retryDelay = attempts >= 4 ? 5000 : 500;
      if (!attempts || millis() - lastAttempt >= retryDelay) {
        if (attempts >= 4) attempts = 0;
        const auto& event = state.events[state.head];
        String body = payload(event.direction == Enter ? "masuk" : "keluar",
                              event.sequence, event.available, false, event.timestamp);
        body += String(",\"event_id\":\"") + DEVICE_ID + "-" + event.sequence + "\"}";
        const uint32_t startedAt = millis();
        const int code = api.postEvent(body);
        const uint32_t elapsedMs = millis() - startedAt;
        lastAttempt = millis();
        if (code == 200) {
          xSemaphoreTake(journalLock, portMAX_DELAY);
          journal.head = (journal.head + 1) % QUEUE_SIZE;
          --journal.count;
          saveJournal();
          const bool hasMore = journal.count > 0;
          xSemaphoreGive(journalLock);
          attempts = 0;
          Serial.printf("[Flask] Event %lu diterima (%lu ms), sisa=%u/%u\n",
                        static_cast<unsigned long>(event.sequence),
                        static_cast<unsigned long>(elapsedMs),
                        event.available, CAPACITY);
          if (hasMore) notifyNetwork();
          continue;
        } else {
          ++attempts;
          Serial.printf("Pengiriman event HTTP %d (%lu ms)\n",
                        code, static_cast<unsigned long>(elapsedMs));
          if (code >= 400 && code < 500 && code != 401 && code != 408 && code != 429) {
            conflict = true;
            xSemaphoreTake(journalLock, portMAX_DELAY);
            journal.fault = true;
            saveJournal();
            ++revision;
            xSemaphoreGive(journalLock);
          }
        }
      }
    }

    const uint32_t hbNow = millis();
    const bool periodic = firstContact || hbNow - lastHeartbeat >= HEARTBEAT_MS;
    const bool dirty = currentRevision != sentRevision;
    const bool announceChange = dirty && state.count == 0 && hbNow - lastHeartbeat >= 100;
    if (periodic || announceChange) {
      lastHeartbeat = hbNow;
      String body = payload("heartbeat", state.sequence, state.available, open, eventTime());
      body += String(",\"boot_seq\":") + state.boot + ",\"heartbeat_seq\":" +
              ++heartbeatSequence + ",\"journal_state\":\"" +
              (state.fault ? "fault" : "ok") + "\",\"gate_direction\":" +
              (cycle == Enter ? "\"masuk\"" : cycle == Exit ? "\"keluar\"" : "null") + "}";
      const uint32_t startedAt = millis();
      const int code = api.postEvent(body);
      const uint32_t elapsedMs = millis() - startedAt;
      if (code == 200) {
        sentRevision = currentRevision;
        Serial.printf("[Flask] Heartbeat OK (%lu ms), sisa=%u/%u gerbang=%s antrean=%u\n",
                      static_cast<unsigned long>(elapsedMs),
                      state.available, CAPACITY, open ? "BUKA" : "TUTUP", state.count);
        if (!state.paired && !state.fault) {
          xSemaphoreTake(journalLock, portMAX_DELAY);
          journal.paired = true;
          saveJournal();
          ++revision;
          xSemaphoreGive(journalLock);
          Serial.println("Baseline diterima Flask");
        }
      } else {
        Serial.printf("[Flask] Heartbeat gagal (%lu ms), kode=%d\n",
                      static_cast<unsigned long>(elapsedMs), code);
      }
    }
  }
}

void configureI2cBus() {
  Wire.begin(LCD_SDA, LCD_SCL);
  Wire.setClock(50000);
  Wire.setTimeOut(25);
}

bool probeI2c(uint8_t addr) {
  Wire.beginTransmission(addr);
  return Wire.endTransmission() == 0;
}

uint8_t detectLcdAddress() {
  const uint8_t candidates[] = {LCD_ADDRESS, 0x27, 0x3F};
  for (uint8_t addr : candidates) {
    if (probeI2c(addr)) return addr;
  }
  return 0;
}

void scanI2cBus() {
  bool found = false;
  for (uint8_t addr = 0x08; addr <= 0x77; ++addr) {
    if (probeI2c(addr)) {
      Serial.printf("[I2C] Perangkat terdeteksi di 0x%02X\n", addr);
      found = true;
    }
  }
  if (!found) Serial.println("[I2C] Tidak ada perangkat I2C terdeteksi di SDA/SCL");
}

bool initLcd(uint8_t addr) {
  if (lcd == nullptr || lcdAddress != addr) {
    delete lcd;
    lcdAddress = addr;
    lcd = new LiquidCrystal_I2C(lcdAddress, 16, 2);
  }
  lcd->init();
  // LiquidCrystal_I2C::init() calls Wire.begin() and resets clock/timeout.
  Wire.setClock(50000);
  Wire.setTimeOut(25);
  lcd->backlight();
  lcd->display();
  lcd->clear();
  lastLine1 = lastLine2 = "";
  lcdReady = true;
  Serial.printf("[LCD] I2C merespons dan diinisialisasi di 0x%02X (50 kHz)\n", lcdAddress);
  return true;
}

void printLine(uint8_t row, String text) {
  if (!lcd) return;
  while (text.length() < 16) text += ' ';
  lcd->setCursor(0, row);
  lcd->print(text.substring(0, 16));
}

bool entryQueueBlocked() {
  const size_t occupied = CAPACITY - journal.available;
  return journal.count + occupied + 2 > QUEUE_SIZE;
}

void updateDisplay(uint32_t now, uint8_t available, bool paired, bool fault, bool queueBlocked) {
  const bool red = fault || !paired || queueBlocked || available == 0 || activeCycle == Enter;
  digitalWrite(LED_RED, red);
  digitalWrite(LED_GREEN, !red);
  static int lastRed = -1;
  if (lastRed != red) {
    Serial.printf("[LED] merah=%s hijau=%s\n", red ? "ON" : "OFF", red ? "OFF" : "ON");
    lastRed = red;
  }
  if (!ENABLE_LCD) return;
  if (!lcdReady || now - lastLcdProbe >= 1000) {
    if (lcdReady && now - lastLcdProbe < 1000) return;
    if (!lcdReady && lastLcdProbe != 0 && now - lastLcdProbe < 1000) return;
    lastLcdProbe = now;
    const uint8_t foundAddr = lcdReady ? (probeI2c(lcdAddress) ? lcdAddress : 0)
                                       : detectLcdAddress();
    if (foundAddr == 0) {
      Serial.println("LCD I2C tidak merespons");
      lcdReady = false;
      Wire.end();
      configureI2cBus();
      return;
    }
    if (!lcdReady) {
      initLcd(foundAddr);
    }
  }
  const String line1 = String("Sisa Slot: ") + available + "/" + CAPACITY;
  String line2;
  if (activeCycle != Idle) {
    const uint8_t frame = ((now - openedAt) / 200) % 3;
    const char* const entryFrames[] = {"  >", " >>", ">>>"};
    const char* const exitFrames[] = {"<  ", "<< ", "<<<"};
    line2 = activeCycle == Enter ? String("MASUK ") + entryFrames[frame]
                                 : String("KELUAR ") + exitFrames[frame];
  } else {
    line2 = fault ? "Gangguan jurnal" :
            !paired ? "Menunggu server" :
            available == 0 || displayFull ? "Parkir Penuh!" :
            queueBlocked ? "Tunggu kirim" : "Status: TUTUP";
  }
  if (line1 != lastLine1) {
    printLine(0, line1);
    lastLine1 = line1;
    Serial.printf("[LCD] L1: %s\n", line1.c_str());
  }
  if (line2 != lastLine2) {
    printLine(1, line2);
    lastLine2 = line2;
    if (activeCycle == Idle) Serial.printf("[LCD] L2: %s\n", line2.c_str());
  }
}

void startCycle(Direction direction, uint32_t now) {
  Servo& gateServo = direction == Enter ? entryServo : exitServo;
  if (ENABLE_SERVO && !gateServo.attached()) {
    Serial.println("[Gerbang] Kanal servo gagal diinisialisasi");
    return;
  }
  if (direction == Enter) {
    if (!journal.paired || journal.fault) {
      Serial.println("[Gerbang] Masuk ditahan: menunggu baseline atau jurnal bermasalah");
      return;
    }
    if (journal.available == 0) {
      displayFull = true;
      Serial.println("[Gerbang] Masuk ditolak: parkir penuh");
      return;
    }
    if (entryQueueBlocked()) {
      Serial.println("[Gerbang] Masuk ditahan: ruang antrean disisakan untuk kendaraan keluar");
      return;
    }
  }
  const bool changesCount = direction == Enter || journal.available < CAPACITY;
  if (changesCount && journal.count == QUEUE_SIZE) {
    journal.fault = true;
    saveJournal();
    ++revision;
    notifyNetwork();
    if (direction == Enter) return;
  }
  if (changesCount && journal.paired && !journal.fault) {
    const uint8_t previous = journal.available;
    if (direction == Enter) --journal.available;
    else ++journal.available;
    const size_t tail = (journal.head + journal.count) % QUEUE_SIZE;
    journal.events[tail] = {++journal.sequence, eventTime(), journal.available, direction};
    ++journal.count;
    journal.interrupted = false;
    if (!saveJournal() && direction == Enter) {
      journal.available = previous;
      --journal.sequence;
      --journal.count;
      return;
    }
    Serial.printf("[Kuota] %s sisa %u -> %u dari %u, event=%lu\n",
                  direction == Enter ? "MASUK" : "KELUAR", previous, journal.available,
                  CAPACITY, static_cast<unsigned long>(journal.sequence));
  } else if (direction == Exit && !changesCount) {
    Serial.println("Sensor keluar aktif saat okupansi nol");
  }
  activeCycle = direction;
  openedAt = now;
  if (ENABLE_SERVO) gateServo.write(0);
  Serial.printf("[Gerbang] Siklus %s dimulai\n", direction == Enter ? "MASUK" : "KELUAR");
  ++revision;
  notifyNetwork();
}

void finishCycle() {
  if (ENABLE_SERVO) {
    Servo& gateServo = activeCycle == Enter ? entryServo : exitServo;
    gateServo.write(90);
  }
  activeCycle = Idle;
  ++revision;
  notifyNetwork();
}

void setup() {
  Serial.begin(115200);
  Serial.printf("[Boot] IR masuk GPIO%u, IR keluar GPIO%u, LED merah GPIO%u, hijau GPIO%u\n",
                IR_IN, IR_OUT, LED_RED, LED_GREEN);
  Serial.printf("[Boot] Servo=%s LCD=%s\n", ENABLE_SERVO ? "aktif" : "nonaktif",
                ENABLE_LCD ? "aktif" : "nonaktif");
  entry.begin();
  departure.begin();
  pinMode(LED_GREEN, OUTPUT);
  pinMode(LED_RED, OUTPUT);
  if (ENABLE_SERVO) {
    entryServo.setPeriodHertz(50);
    entryServo.attach(SERVO_IN_PIN, 500, 2400);
    entryServo.write(90);
    exitServo.setPeriodHertz(50);
    exitServo.attach(SERVO_OUT_PIN, 500, 2400);
    exitServo.write(90);
    Serial.printf("[Boot] Servo masuk GPIO%u, servo keluar GPIO%u\n",
                  SERVO_IN_PIN, SERVO_OUT_PIN);
  }
  if (ENABLE_LCD) {
    delay(100);
    configureI2cBus();
    scanI2cBus();
  }
  journalLock = xSemaphoreCreateMutex();
  const bool storageReady = preferences.begin(JOURNAL_NAMESPACE, false);
  const size_t stored = storageReady ? preferences.getBytesLength("journal") : 0;
  if (stored == 0) {
    journal.format = JOURNAL_FORMAT;
    journal.available = INITIAL_AVAILABLE;
    journal.fault = !storageReady;
#if defined(PARKING_RECOVERY_SEQUENCE) && defined(PARKING_RECOVERY_BOOT)
    if (storageReady) {
      journal.sequence = PARKING_RECOVERY_SEQUENCE;
      journal.boot = PARKING_RECOVERY_BOOT;
      journal.paired = true;
      Serial.printf("[Kuota] Baseline pemulihan event=%lu\n",
                    static_cast<unsigned long>(journal.sequence));
    }
#endif
  } else if (stored != sizeof(journal) ||
             preferences.getBytes("journal", &journal, sizeof(journal)) != sizeof(journal) ||
             journal.format != JOURNAL_FORMAT || journal.available > CAPACITY ||
             journal.head >= QUEUE_SIZE || journal.count > QUEUE_SIZE) {
    journal = {};
    journal.format = JOURNAL_FORMAT;
    journal.available = INITIAL_AVAILABLE;
    journal.fault = true;
  }
  if (journal.interrupted) journal.fault = true;
  ++journal.boot;
  saveJournal();
  Serial.printf("[Kuota] Boot: sisa=%u/%u, antrean=%u, jurnal=%s\n", journal.available,
                CAPACITY, journal.count, journal.fault ? "fault" : "ok");
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.setMinSecurity(WIFI_AUTH_WPA2_PSK);
  Serial.println("[WiFi] Menghubungkan ke jaringan yang dikonfigurasi");
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  configTime(0, 0, NTP_SERVER, "time.google.com", "time.cloudflare.com");
  xTaskCreate(networkTask, "parking-http", 8192, nullptr, 1, &networkTaskHandle);
}

void loop() {
  const uint32_t now = millis();
  const bool in = entry.update(now);
  const bool out = departure.update(now);
  static int lastRaw = -1;
  static uint32_t lastRawLog = 0;
  const int raw = (entry.rawLow() ? 1 : 0) | (departure.rawLow() ? 2 : 0);
  if (raw != lastRaw && (lastRaw == -1 || now - lastRawLog >= 100)) {
    Serial.printf("[IR raw] masuk=%s keluar=%s (LOW=terdeteksi)\n",
                  entry.rawLow() ? "LOW" : "HIGH", departure.rawLow() ? "LOW" : "HIGH");
    lastRaw = raw;
    lastRawLog = now;
  }
  if (!entry.active()) displayFull = false;
  if (out) waiting = Exit;
  else if (in && waiting == Idle) waiting = Enter;
  if ((waiting == Exit && !departure.active()) ||
      (waiting == Enter && !entry.active())) waiting = Idle;
  xSemaphoreTake(journalLock, portMAX_DELAY);
  if (activeCycle != Idle && now - openedAt >= OPEN_MS) finishCycle();
  if (activeCycle == Idle && waiting != Idle) {
    startCycle(waiting, now);
    waiting = out && in && entry.active() ? Enter : Idle;
  }
  const uint8_t available = journal.available;
  const bool paired = journal.paired;
  const bool fault = journal.fault;
  const bool queueBlocked = entryQueueBlocked();
  xSemaphoreGive(journalLock);
  updateDisplay(now, available, paired, fault, queueBlocked);
  delay(5);
}
