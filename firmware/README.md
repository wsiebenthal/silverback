# Sensor firmware

ESP32 sketch that reads a digital PIR pin and writes Silver Back events to USB serial. The event text is specified in [docs/protocol.md](../docs/protocol.md).

This build is USB serial only. BLE, Wi-Fi, time-of-flight, and sleep are tracked in [ROADMAP.md](../ROADMAP.md).

## Wiring

Reference design for an ESP32 dev board and an HC-SR501. This is a bench circuit, not a finished product.

```
USB host (computer)          ESP32                      HC-SR501
      |                      GPIO 27 <------------------ OUT
      | USB serial           GND ------------------------ GND
      |--------------------  5V or VIN ----------------> VCC
```

ESP32 GPIO pins are not 5 V tolerant. Power the HC-SR501 from 5 V (its VCC range is typically about 4.5 V to 20 V) and measure OUT before you connect it. Many modules drive OUT to about 3.3 V. If a meter shows 5 V on OUT, put a divider or a level shifter in series (for example 10 kΩ from OUT to the GPIO and 20 kΩ from the GPIO to ground) before trusting the pin.

GPIO 27 uses the internal pulldown, so an open connector reads LOW and the sketch reports `clear` after the debounce. The module has to drive the pin HIGH for `approach`.

The onboard LED on GPIO 2 stays off during the 60 second warmup, then follows the level that was emitted (on after approach, off after clear). LED polarity differs across dev boards. That LED behavior was not checked on a board. Set `SILVERBACK_LED_PIN` to `-1` in `platformio.ini` to disable it.

HC-SR501 modules often need up to a minute after power-up before the output means anything, and the two pots set sensitivity and hold time. The sketch source holds presence lines for `SB_WARMUP_MS` (60 seconds) and then emits the debounced level once. Heartbeats still go out during that minute. This was not flashed. A board running an older 0.1.0 image still emits the early edges. The desktop ignores presence lines whose `uptime_ms` is below `warmup_ms`, so those edges do not run actions.

## Build

The project is set up for [PlatformIO](https://platformio.org/). From this directory:

```bash
pio run -e esp32dev
pio run -e esp32dev -t upload
pio device monitor -b 115200
```

`platformio.ini` pins `espressif32` 8.0.0. An earlier tree completed `pio run -e esp32dev` with that pin. This warmup change was not rebuilt with PlatformIO and was not flashed. The state machine is compiled and run on the host by `make test-firmware` (also part of `make test`). `src/main.cpp` is still a single Arduino sketch plus `presence.c`, so the Arduino IDE can compile it too if an ESP32 board package is installed. A desktop test reads the sketch to check that the event vocabulary and the warmup constant are still there.

Pins and the LED live in `platformio.ini` as build flags (`SILVERBACK_PIR_PIN`, `SILVERBACK_LED_PIN`). Active level defaults to `HIGH` inside the sketch (`SILVERBACK_PIR_ACTIVE`).

## What you should see

After reset, a line like:

```json
{"v":1,"type":"hello","sensor":"pir","transport":"usb-serial","fw":"0.1.0","seq":0,"uptime_ms":1}
```

The host state machine then waits 60 seconds before the first `presence` line. That line is the level that has been stable for the 200 ms debounce (`approach` when the pin is HIGH, `clear` when it is LOW). Further edges emit another `presence` line. A `heartbeat` line still follows every 30 seconds, including during the warmup. This timing was checked in `firmware/test/test_presence.c`, not on a serial monitor attached to a board. A sample session is in [docs/examples/session.ndjson](../docs/examples/session.ndjson). The version string is still `0.1.0` because the JSON shape did not change.

Point the sensor at the entrance to the desk or cubicle, not at the person who is already sitting there. The firmware cannot tell those two motions apart.
