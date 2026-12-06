#ifndef SILVERBACK_PRESENCE_H
#define SILVERBACK_PRESENCE_H

/*
 * Debounce for the existing digital PIR pin.
 *
 * The desktop also ignores presence lines whose uptime_ms is below its
 * warmup_ms. That covers a board running an older image that still emits
 * edges during the first minute. This state machine was exercised by the
 * host test in firmware/test. It has not been flashed.
 */

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define SB_DEBOUNCE_MS 200u
#define SB_HEARTBEAT_MS 30000u
#define SB_WARMUP_MS 60000u

typedef enum {
  SB_EVT_NONE = 0,
  SB_EVT_APPROACH = 1,
  SB_EVT_CLEAR = 2,
  SB_EVT_HEARTBEAT = 3
} SbEvent;

typedef struct {
  int last_reading;
  int stable;    /* -1 until the first debounced level */
  int announced; /* -1 none, 0 clear, 1 approach */
  uint32_t boot_ms;
  uint32_t last_change_ms;
  uint32_t last_heartbeat_ms;
} SbPresence;

void sb_presence_init(SbPresence *state, int reading, uint32_t now_ms);

/* reading is 0 or 1. active_high non-zero means 1 is approach.
 * During the warmup window the level is tracked and no presence event is
 * returned. The first call after warmup announces the debounced level once.
 * Unsigned subtraction handles millis() wrap. */
SbEvent sb_presence_step(
    SbPresence *state,
    int reading,
    uint32_t now_ms,
    int active_high,
    uint32_t debounce_ms,
    uint32_t heartbeat_ms,
    uint32_t warmup_ms);

#ifdef __cplusplus
}
#endif

#endif
