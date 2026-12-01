#pragma once

constexpr char DEVICE_ID[] = "gate-01";
constexpr uint8_t CAPACITY = 5;
constexpr char JOURNAL_NAMESPACE[] = "parking-five";
constexpr uint8_t INITIAL_AVAILABLE = CAPACITY;
constexpr uint8_t IR_IN = 18;
constexpr uint8_t IR_OUT = 19;
constexpr uint8_t SERVO_IN_PIN = 25;
constexpr uint8_t SERVO_OUT_PIN = 32;
constexpr uint8_t LED_GREEN = 26;
constexpr uint8_t LED_RED = 27;
constexpr uint8_t LCD_SDA = 21;
constexpr uint8_t LCD_SCL = 22;
constexpr uint8_t LCD_ADDRESS = 0x27;
constexpr bool ENABLE_SERVO = true;
constexpr bool ENABLE_LCD = true;
constexpr uint32_t DEBOUNCE_MS = 25;
constexpr uint32_t IR_REARM_MS = 300;
constexpr uint32_t OPEN_MS = ENABLE_SERVO ? 2000 : 500;
constexpr uint32_t HEARTBEAT_MS = 10000;
