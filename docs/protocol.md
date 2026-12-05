# Sensor event protocol

Version 1. This is the event the desktop app acts on. `silverback trigger` synthesizes an approach, and `silverback listen --stdin` reads the same lines from a file, so the app can be built with no sensor attached. The optional ESP32 sketch in `firmware/` emits these lines on USB serial when a board is available. The sample in [examples/session.ndjson](examples/session.ndjson) is a valid session.

## Transport

USB serial, 115200 baud, 8 data bits, no parity, 1 stop bit. Each event is one UTF-8 JSON object followed by a newline (`\n` or `\r\n`). There is no binary frame in version 1.

A receiver may reject a line longer than 1024 characters. The firmware lines are short and contain only fixed tokens plus decimal integers, so they stay well under that limit.

BLE and Wi-Fi are not part of this version. A later revision will choose a frame (the same JSON line inside a notify, or a length prefix). Clients should wait for that revision instead of guessing a frame.

## Object

| Field | Required | Meaning |
| --- | --- | --- |
| `v` | yes | Integer `1`. Booleans and strings are rejected. |
| `type` | yes | `hello`, `presence`, or `heartbeat`. |
| `state` | on `presence` | `approach` or `clear`. Rejected on other types. |
| `sensor` | no | Non-empty string. The current sketch sends `pir`. |
| `transport` | no | Non-empty string. The current sketch sends `usb-serial`. |
| `fw` | no | Non-empty firmware version string. |
| `seq` | no | Integer ≥ 0. The sketch counts every emitted line, including `hello`, and starts at 0 after reset. |
| `uptime_ms` | no | Integer ≥ 0. `millis()` on the sketch. |

Unknown fields are ignored so a later firmware can add keys without breaking an older desktop build. A JSON `null` on an optional field is treated as absent. `seq` and `uptime_ms` have to be integers; a float or a numeric string is rejected.

## What each event means

`hello` is written once from `setup()`. The desktop logs the firmware version and transport. It does not run actions.

`presence` with `state` `approach` means the pin has settled at the active level (HIGH by default) for the firmware debounce, which is 200 ms. If `uptime_ms` is present and below `warmup_ms` (60000 by default, 0 disables it), the desktop logs the line and does not run actions. That covers the first minute of an HC-SR501, including a stock 0.1.0 sketch that still emits those edges. A line with no `uptime_ms` is not treated as warmup. Warmup uses the sensor clock, not the time between lines in a file.

Outside warmup, the desktop runs the enabled actions and remembers windows it minimized. Further `approach` lines in that same `listen` process do not run the list again until `clear`. Separately, an `approach` inside `debounce_ms` on the computer's clock (2000 ms in the example) is logged and dropped. A `clear` does not reset that window. `hello` resets the debounce window and does not forget the minimized windows. The one-shot command `silverback trigger` does not consult warmup, the debouncer, or restore.

`presence` with `state` `clear` means the pin has settled away from the active level. During warmup the desktop logs it and does not restore. After warmup, `listen` restores the windows it minimized in that process. `trigger` does not restore, because it exits before a `clear` arrives. The memory is not written to disk.

`heartbeat` is written every 30 seconds. The desktop logs it. It does not include whether someone is currently present, so a listener that attaches in the middle of an occupancy waits for the next edge. Carrying that state on the heartbeat is future work.

`seq` does not have to be gapless for the desktop to accept a line. A gap is a sign that a line was dropped.

## Desktop behavior that is part of the contract

| Input | Desktop result in 0.1.0 |
| --- | --- |
| `hello` | Log `hello fw=… transport=…`. |
| `presence` / `approach`, `uptime_ms` below `warmup_ms` | Log `approach ignored during sensor warmup`. |
| `presence` / `approach`, outside warmup, debounce, and any open session | Run enabled actions and remember minimized windows. |
| `presence` / `approach`, inside the debounce window | Log `approach suppressed by debounce`. |
| `presence` / `approach`, session already open | Log `approach ignored; session already open`. |
| `presence` / `clear`, during warmup | Log `clear ignored during sensor warmup`. |
| `presence` / `clear`, windows were minimized | Restore them. |
| `presence` / `clear`, nothing to restore | Log `clear received; nothing to restore`. |
| `heartbeat` | Log `heartbeat`. |
| Empty line | Skip. |
| Anything the parser rejects | Log `ignored: …` and keep reading. |

`silverback listen` stays up when an action fails (a window title that is not open, for example). A failed restore still ends the session. `silverback trigger` exits `1` when an implemented action fails, and exits `2` when the config or the serial port is unusable. Stub actions (`hide`, `close`, `focus`) are reported and do not by themselves change the exit code.

## Browser message

This is separate from the sensor line. The extension service worker accepts a runtime message:

```json
{ "type": "privacy_trigger", "state": "approach" }
```

`state` other than `approach` is acknowledged and ignored. The popup **Send test trigger** button sends this message. The desktop app does not send it yet. When native messaging exists, the host should deliver this same object. The sensor NDJSON stays on the serial port; the browser message is the desktop-to-extension shape.

## Worked example

```json
{"v":1,"type":"hello","sensor":"pir","transport":"usb-serial","fw":"0.1.0","seq":0,"uptime_ms":20}
{"v":1,"type":"presence","state":"approach","sensor":"pir","transport":"usb-serial","fw":"0.1.0","seq":1,"uptime_ms":800}
{"v":1,"type":"presence","state":"approach","sensor":"pir","transport":"usb-serial","fw":"0.1.0","seq":2,"uptime_ms":65000}
{"v":1,"type":"presence","state":"clear","sensor":"pir","transport":"usb-serial","fw":"0.1.0","seq":3,"uptime_ms":90000}
```

With the default `warmup_ms` of 60000, the line at 800 ms is logged and ignored. The line at 65000 ms runs actions. The clear restores windows minimized by that `listen` process. Replay the longer sample, which also shows a debounced second approach:

```bash
python -m silverback listen --stdin --dry-run \
  --config desktop/silverback.config.example.json \
  < docs/examples/session.ndjson
```
