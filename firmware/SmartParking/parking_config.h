#pragma once

constexpr char DEVICE_ID[] = "gate-01";
constexpr uint8_t CAPACITY = 4;
constexpr uint8_t INITIAL_AVAILABLE = CAPACITY;
constexpr uint8_t IR_IN = 18;
constexpr uint8_t IR_OUT = 19;
constexpr uint8_t SERVO_PIN = 25;
constexpr uint8_t LED_GREEN = 26;
constexpr uint8_t LED_RED = 27;
constexpr uint8_t LCD_SDA = 21;
constexpr uint8_t LCD_SCL = 22;
constexpr uint8_t LCD_ADDRESS = 0x27;
constexpr bool ENABLE_SERVO = false;
constexpr bool ENABLE_LCD = false;
constexpr uint32_t DEBOUNCE_MS = 35;
constexpr uint32_t IR_REARM_MS = 1000;
constexpr uint32_t OPEN_MS = 2000;
constexpr uint32_t HEARTBEAT_MS = 10000;
