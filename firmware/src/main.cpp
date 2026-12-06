// Silver Back sensor firmware 0.1.0
//
// Reads a digital presence pin and writes one JSON object per line on USB
// serial. The line format is docs/protocol.md. This sketch does not speak
// BLE or Wi-Fi, and it does not sleep.
//
// Reference wiring (ESP32 dev board + HC-SR501):
//   GPIO 27  <-- OUT     (internal pulldown; HIGH means approach)
//   GND      --- GND
//   5V / VIN --> VCC     (the module wants about 5 V)
// Confirm OUT is 3.3 V before connecting it. ESP32 pins are not 5 V tolerant.
//
// HC-SR501 can chatter for up to a minute after power-up. Presence lines are
// held back for SB_WARMUP_MS (60 seconds) after setup(). The desktop also
// ignores presence lines whose uptime_ms is below warmup_ms, so a board
// still running an older image does not retrigger actions during that
// minute. This source has not been flashed and has not been measured on a
// board. The host test firmware/test/test_presence.c covers the state machine.
//
// The strings below are fixed tokens. Nothing from the pin is copied into
// the JSON text.

#include <Arduino.h>

#include "presence.h"

#ifndef SILVERBACK_PIR_PIN
#define SILVERBACK_PIR_PIN 27
#endif

#ifndef SILVERBACK_LED_PIN
#define SILVERBACK_LED_PIN 2
#endif

#ifndef SILVERBACK_PIR_ACTIVE
#define SILVERBACK_PIR_ACTIVE HIGH
#endif

static const char *FW_VERSION = "0.1.0";
static const uint32_t BAUD = 115200;

static SbPresence sensor;
static uint32_t seq = 0;

static void emit(const char *type, const char *state) {
  Serial.print(F("{\"v\":1,\"type\":\""));
  Serial.print(type);
  Serial.print('"');
  if (state != nullptr) {
    Serial.print(F(",\"state\":\""));
    Serial.print(state);
    Serial.print('"');
  }
  Serial.print(F(",\"sensor\":\"pir\",\"transport\":\"usb-serial\",\"fw\":\""));
  Serial.print(FW_VERSION);
  Serial.print(F("\",\"seq\":"));
  Serial.print(seq++);
  Serial.print(F(",\"uptime_ms\":"));
  Serial.print(millis());
  Serial.println('}');
  Serial.flush();
}

static void setLed(bool occupied) {
  if (SILVERBACK_LED_PIN < 0) {
    return;
  }
  digitalWrite(SILVERBACK_LED_PIN, occupied ? HIGH : LOW);
}

static int pinLevel() {
  return digitalRead(SILVERBACK_PIR_PIN) == HIGH ? 1 : 0;
}

void setup() {
  if (SILVERBACK_LED_PIN >= 0) {
    pinMode(SILVERBACK_LED_PIN, OUTPUT);
    digitalWrite(SILVERBACK_LED_PIN, LOW);
  }
  pinMode(SILVERBACK_PIR_PIN, INPUT_PULLDOWN);
  Serial.begin(BAUD);
  sb_presence_init(&sensor, pinLevel(), millis());
  emit("hello", nullptr);
}

void loop() {
  const uint32_t now = millis();
  const int active_high = (SILVERBACK_PIR_ACTIVE == HIGH) ? 1 : 0;
  const SbEvent event = sb_presence_step(
      &sensor,
      pinLevel(),
      now,
      active_high,
      SB_DEBOUNCE_MS,
      SB_HEARTBEAT_MS,
      SB_WARMUP_MS);

  if (event == SB_EVT_APPROACH || event == SB_EVT_CLEAR) {
    const bool occupied = event == SB_EVT_APPROACH;
    setLed(occupied);
    emit("presence", occupied ? "approach" : "clear");
    return;
  }
  if (event == SB_EVT_HEARTBEAT) {
    emit("heartbeat", nullptr);
  }
}
