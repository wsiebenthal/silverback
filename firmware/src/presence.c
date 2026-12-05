#include "presence.h"

static int as_level(int reading) {
  return reading ? 1 : 0;
}

static int occupied_for(int level, int active_high) {
  if (active_high) {
    return level ? 1 : 0;
  }
  return level ? 0 : 1;
}

void sb_presence_init(SbPresence *state, int reading, uint32_t now_ms) {
  state->last_reading = as_level(reading);
  state->stable = -1;
  state->announced = -1;
  state->boot_ms = now_ms;
  state->last_change_ms = now_ms;
  state->last_heartbeat_ms = now_ms;
}

SbEvent sb_presence_step(
    SbPresence *state,
    int reading,
    uint32_t now_ms,
    int active_high,
    uint32_t debounce_ms,
    uint32_t heartbeat_ms,
    uint32_t warmup_ms) {
  int level = as_level(reading);
  int in_warmup;
  int occupied;

  if (level != state->last_reading) {
    state->last_reading = level;
    state->last_change_ms = now_ms;
  }

  if (state->stable != level && (now_ms - state->last_change_ms) >= debounce_ms) {
    state->stable = level;
  }

  in_warmup = warmup_ms > 0 && (now_ms - state->boot_ms) < warmup_ms;
  if (!in_warmup && state->stable != -1) {
    occupied = occupied_for(state->stable, active_high);
    if (state->announced != occupied) {
      state->announced = occupied;
      return occupied ? SB_EVT_APPROACH : SB_EVT_CLEAR;
    }
  }

  if ((now_ms - state->last_heartbeat_ms) >= heartbeat_ms) {
    state->last_heartbeat_ms = now_ms;
    return SB_EVT_HEARTBEAT;
  }
  return SB_EVT_NONE;
}
