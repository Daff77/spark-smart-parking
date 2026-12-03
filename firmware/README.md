# Firmware ESP32 Smart Parking

Sketch `SmartParking/SmartParking.ino` memakai ESP32 DevKit berbasis ESP-WROOM-32, satu sensor IR aktif LOW dan satu servo per gerbang, satu LCD I2C, serta dua LED. Arduino Uno R3 mendapat daya dari USB dan menyediakan 5 V untuk rangkaian LCD. Uno tidak memerlukan sketch tambahan.

## Pemasangan kabel

Cabut USB dan matikan catu servo sebelum memasang atau memindahkan kabel. Ikuti tulisan pada papan. Label `D18` atau `IO18`, misalnya, mengacu pada GPIO18. Pada breadboard, lubang A–E dalam satu baris saling terhubung. Celah tengah memisahkan sisi A–E dari F–J. Jika rel panjang terputus di tengah, pakai lubang pada satu segmen yang tersambung. [Pinout ESP32 DevKitC V4 dari Espressif](https://docs.espressif.com/projects/esp-dev-kits/en/latest/esp32/esp32-devkitc/user_guide.html)

### 1. Daya dan GND bersama

| Dari | Ke | Fungsi |
| --- | --- | --- |
| Port USB ESP32 | Laptop lewat kabel USB data | Daya ESP32, upload, dan Serial Monitor |
| Pin `3V3` ESP32 | Rel `+` kiri breadboard | Daya 3,3 V untuk periferal yang mendukungnya |
| Pin `GND` ESP32 | Rel `−` kiri breadboard| GND bersama |
| Port USB Arduino Uno | Laptop lewat kabel USB | Daya Uno dan LCD |
| Pin `5V` Arduino Uno | `VCC` LCD dan `HV` pengalih level | Daya rangkaian LCD |
| Pin `GND` Arduino Uno | Rel GND bersama | Referensi ESP32, Uno, dan LCD |
| Negatif catu servo | Rel `−` kiri breadboard | Menyatukan GND catu servo dan ESP32 |
| Positif catu servo | Jalur daya khusus kedua servo | Daya sesuai tegangan dan arus kedua servo |

Pisahkan jalur positif 3,3 V ESP32, 5 V LCD dari Uno, dan daya servo. Hubungkan GND Uno dan GND ESP32. Saat kedua papan diberi daya lewat USB, biarkan pin 5 V Uno dan 5 V ESP32 terpisah. Gunakan jumper female–male dari pin modul yang menonjol ke breadboard, dan male–male antar lubang breadboard.

### 2. Sensor IR masuk dan keluar

Tabel ini berlaku untuk modul IR yang mendukung catu **3,3 V** dan punya keluaran digital aktif LOW. Jika modul punya `DO` dan `AO`, gunakan `DO`.

| Pin sensor | Sensor masuk | Sensor keluar |
| --- | --- | --- |
| `VCC` | Rel `+` kiri (3,3 V) | Rel `+` kiri (3,3 V) |
| `GND` | Rel `−` kiri | Rel `−` kiri |
| `OUT` atau `DO` | Ke `A3`, lalu `C3` ke **GPIO18** | Ke `A5`, lalu `C5` ke **GPIO19** |
| `AO`, jika ada | Kosong | Kosong |

Jika sensor membutuhkan catu 5 V, pastikan sinyal yang sampai ke GPIO sudah diturunkan ke level 3,3 V. Saat sensor aktif, Serial Monitor seharusnya menampilkan `LOW` pada jalur yang diuji. [Batas tegangan GPIO ESP32](https://documentation.espressif.com/esp32_datasheet_en.pdf)

### 3. Servo masuk dan keluar

Periksa fungsi tiap kabel pada label atau spesifikasi servo karena warna kabel bisa berbeda. Kedua servo berbagi catu sesuai spesifikasinya, dengan arus yang cukup saat keduanya diberi daya.

| Kabel servo | Servo masuk SG92R | Servo keluar SG90 |
| --- | --- | --- |
| Sinyal `S` | **GPIO16 (RX2)** ESP32 DevKit V1 | **GPIO17 (TX2)** ESP32 DevKit V1 |
| Daya `V+` | Positif catu servo | Positif catu servo |
| GND `−` | Negatif catu servo | Negatif catu servo |

Negatif catu servo harus tersambung ke **GND ESP32**. Uji servo sebelum memasang lengan palang agar posisi mekanisnya bisa dikalibrasi. Firmware memerintahkan **0° untuk buka** dan **90° untuk tutup** pada masing-masing palang.

### 4. LED merah dan hijau

Gunakan satu resistor **220–330 Ω** per LED. Kaki panjang LED biasanya anoda `+` dan kaki pendek katoda `−`.

| Komponen atau jumper | LED merah | LED hijau |
| --- | --- | --- |
| Kabel sinyal | **GPIO27** ke `A9` | **GPIO26** ke `A15` |
| Kaki resistor | `D9` dan `D12` | `D15` dan `D18` |
| Anoda LED `+` | `A12` | `A18` |
| Katoda LED `−` | `A13` | `A19` |
| Jumper GND | `B13` ke rel `−` kiri | `B19` ke rel `−` kiri |

Jalur LED merah melewati GPIO27, resistor, LED, lalu GND. Jalur LED hijau memakai GPIO26 dengan susunan yang sama. Cari label `IO27` atau `D27` dan `IO26` atau `D26` pada papan. Kedua kaki masing-masing LED masuk ke baris yang berbeda.

### 5. LCD 16×2 I2C

Gunakan pengalih level I2C dua arah dengan sisi LV menghadap ESP32 dan sisi HV menghadap LCD. Firmware memeriksa alamat LCD `0x27` dan `0x3F`.

| Pin | Sambungkan ke |
| --- | --- |
| `LV` pengalih level | Pin `3V3` ESP32 |
| `HV` pengalih level | Pin `5V` Arduino Uno |
| `GND` pengalih level | Rel GND bersama |
| `LV1` dan `HV1` | GPIO21 ESP32 ke `LV1`, lalu `HV1` ke `SDA` LCD |
| `LV2` dan `HV2` | GPIO22 ESP32 ke `LV2`, lalu `HV2` ke `SCL` LCD |
| `VCC` LCD | Pin `5V` Arduino Uno |
| `GND` LCD | Rel GND bersama |

Jika pengalih level punya GND di kedua sisi, sambungkan keduanya ke rel GND bersama. Kedua servo memakai catu terpisah sesuai spesifikasinya. [Referensi pengalih level I2C dari TI](https://www.ti.com/product/PCA9306)

Sebelum menyalakan rangkaian, pastikan rel 3,3 V, GND, dan positif catu servo terpisah. Setelah menyala, cek kedua IR saat area kosong, uji satu servo per gerbang, lalu cocokkan angka LCD dengan dashboard. Jika lampu latar LCD menyala dan teks kosong, putar potensiometer kontras di backpack perlahan.

## Uji meja

Profil lima slot menggunakan penyimpanan ESP32 `parking-five`. Gunakan database khusus profil ini pada Flask dan mulai dengan area kosong. Versi yang dipakai saat ini mengaktifkan kedua servo dan LCD. Untuk uji meja, pin periferal boleh dibiarkan kosong dengan flag yang sesuai diatur ke `false` sebelum upload.

Sensor menghitung satu deteksi setelah sinyal LOW stabil selama 25 ms. Setelah deteksi atau boot, sensor perlu membaca HIGH selama 300 ms untuk siap mendeteksi. Gerbang diproses bergantian dan dashboard menampilkan status siklus yang sedang aktif.

1. Jalankan Flask dan Caddy sesuai [panduan HTTPS/JWT](../deploy/README.md). Gunakan database perangkat yang terpisah dari simulator. Salin kredensial ke `SmartParking/secrets.h` dan pastikan nama host HTTPS dapat diresolusi oleh ESP32.
2. Sambungkan ESP32 dengan kabel USB data. Jalankan perintah di bawah dari **root proyek**. Ganti `COM7` dengan port ESP32 yang muncul pada `board list`.

```powershell
arduino-cli board list
arduino-cli compile --fqbn esp32:esp32:esp32 firmware/SmartParking
arduino-cli upload -p COM7 --fqbn esp32:esp32:esp32 firmware/SmartParking
arduino-cli monitor -p COM7 --config baudrate=115200
```

3. Setelah boot, cari `[WiFi] Terhubung`, `[TLS] Jam sinkron` dan `[Flask] Heartbeat OK`. Pada pemasangan pertama, tunggu juga `Baseline diterima Flask`. Dengan parkir kosong dan baseline berhasil, dashboard menampilkan lima slot kosong dan LED hijau menyala. LED merah menyala selama firmware menunggu baseline awal.
4. Jauhkan benda dari kedua sensor hingga `[IR raw] masuk=HIGH keluar=HIGH`. Dekatkan benda ke sensor masuk. Sensor masuk berubah menjadi LOW, LED merah menyala selama siklus, dan log menunjukkan `[Kuota] MASUK sisa 5 -> 4`. Setelah ACK Flask, dashboard menampilkan empat slot kosong. LED hijau menyala kembali.
5. Angkat benda sampai sensor masuk kembali HIGH. Dekatkan benda ke sensor keluar. Log menunjukkan `[Kuota] KELUAR sisa 4 -> 5` dan dashboard kembali menampilkan lima slot kosong. LED tetap hijau selama siklus keluar selama masih ada slot. Status Buka/Tutup pada dashboard menunjukkan siklus gerbang yang aktif.

Jika `board list` hanya menampilkan port Bluetooth, cek kabel USB data dan port yang muncul saat ESP32 dicabut lalu dipasang kembali. Jika Wi-Fi tersambung tetapi belum ada heartbeat, periksa urutan log NTP, nama DNS, CA, kredensial, dan apakah Caddy dapat dijangkau dari LAN. Uji pertama 5 → 4 → 5 memakai baseline kosong. Perangkat yang sudah pernah digunakan memulihkan kuota tersimpan saat restart.

## Build dan upload

1. Di Arduino IDE, pasang board **esp32 by Espressif Systems 3.3.5** dan pustaka **ESP32Servo 3.0.9**, **LiquidCrystal I2C 1.1.2**, serta **ArduinoJson 7.4.2**. Pilih **ESP32 Dev Module** dan port USB perangkat.
2. Pada folder `SmartParking`, salin `secrets.example.h` menjadi `secrets.h`. Isi SSID dan kata sandi Wi-Fi 2,4 GHz WPA2 atau lebih tinggi, URL dasar HTTPS, rahasia provisioning perangkat, CA server dalam format PEM, dan server NTP yang dapat dijangkau dari LAN. File ini dikecualikan dari Git.
3. Cocokkan `DEVICE_ID`, `CAPACITY`, dan interval heartbeat di `parking_config.h` dengan `config/parking.json`. Mulai operasi pertama dengan parkir kosong atau sesuaikan `INITIAL_AVAILABLE` dengan hitungan fisik saat database dan NVS masih baru.
4. Jalankan server dengan konfigurasi [HTTPS/JWT](../deploy/README.md). Laptop dan ESP32 harus dapat saling menjangkau pada LAN yang sama. Izin firewall, jika diperlukan, dibatasi pada jaringan privat uji dan port HTTPS Caddy.
5. Upload sketch dan buka Serial Monitor di **115200 baud**. Tunggu pesan `Baseline diterima Flask` pada pemasangan pertama. Dashboard akan menampilkan kuota setelah heartbeat awal. Firmware menunggu sinkronisasi jam sebelum TLS. Jika kendaraan dicatat saat jam belum sinkron setelah restart, event tetap masuk antrean dengan `occurred_at: null` dan Flask memulai ulang jendela observasi untuk prediksi.

ESP32 mengirim heartbeat berkala setiap 10 detik dan ketika status palang berubah. Event kendaraan dikirim saat siklus dimulai. Jurnal NVS menyimpan kuota, nomor urut, penanda siklus, dan hingga 32 event tertunda. Retry memakai ID yang sama. Setelah server mengakui event, firmware menghapusnya dari antrean. Saat jurnal bermasalah, akses masuk ditahan dan jalur keluar tetap dilayani. Pertahankan database Flask dan NVS sebagai satu pasangan. Pemulihan setelah selisih hitungan memerlukan pengecekan kuota fisik dan baseline terkoordinasi.

## Uji prototipe

1. Pada parkir kosong, pastikan LCD menampilkan lima slot dan LED hijau menyala setelah baseline diterima.
2. Aktifkan sensor masuk menggunakan mobil miniatur. Palang masuk membuka sekitar dua detik, LED merah menyala selama siklus, dan kuota dashboard turun satu saat siklus dimulai. Pastikan palang keluar tetap tertutup. Tahan mobil di sensor untuk memastikan hitungan tetap satu.
3. Ulangi sampai penuh. Percobaan masuk berikutnya harus tetap ditutup dengan pesan `Parkir Penuh!`.
4. Aktifkan sensor keluar. Palang keluar membuka, palang masuk tetap tertutup, dan kuota naik satu. Pada okupansi nol, sensor keluar masih membuka palang dan kuota tetap lima.
5. Lepas jaringan selama lebih dari 30 detik. Dashboard harus menandai data lama. Coba satu siklus saat putus, sambungkan kembali, lalu cocokkan kuota LCD dan dashboard. Ulangi dengan restart perangkat setelah siklus selesai tetapi sebelum pengiriman.
6. Uji putus daya saat palang terbuka. Saat boot ulang, firmware harus menandai gangguan jurnal sampai petugas mengecek ulang hitungan fisik.
