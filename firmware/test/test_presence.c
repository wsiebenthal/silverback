#include "presence.h"

#include <stdint.h>
#include <stdio.h>

static int failures = 0;

static void expect_event(SbEvent got, SbEvent want, const char *msg) {
  if (got != want) {
    fprintf(stderr, "fail: %s (got %d, want %d)\n", msg, (int)got, (int)want);
    failures++;
  }
}

static void test_warmup_holds_a_high_pin(void) {
  SbPresence state;
  sb_presence_init(&state, 1, 0);
  expect_event(sb_presence_step(&state, 1, 199, 1, 200, 30000, 1000), SB_EVT_NONE, "before debounce");
  expect_event(sb_presence_step(&state, 1, 200, 1, 200, 30000, 1000), SB_EVT_NONE, "debounced but still warmup");
  expect_event(sb_presence_step(&state, 1, 999, 1, 200, 30000, 1000), SB_EVT_NONE, "end of warmup is exclusive");
  expect_event(sb_presence_step(&state, 1, 1000, 1, 200, 30000, 1000), SB_EVT_APPROACH, "announce approach once warmup ends");
  expect_event(sb_presence_step(&state, 1, 1001, 1, 200, 30000, 1000), SB_EVT_NONE, "same level does not repeat");
}

static void test_warmup_holds_a_low_pin(void) {
  SbPresence state;
  sb_presence_init(&state, 0, 0);
  expect_event(sb_presence_step(&state, 0, 1000, 1, 200, 30000, 1000), SB_EVT_CLEAR, "announce clear for an idle pin");
  expect_event(sb_presence_step(&state, 0, 1001, 1, 200, 30000, 1000), SB_EVT_NONE, "clear does not repeat");
}

static void test_glitch_during_warmup_does_not_stick(void) {
  SbPresence state;
  sb_presence_init(&state, 0, 0);
  expect_event(sb_presence_step(&state, 1, 50, 1, 200, 30000, 1000), SB_EVT_NONE, "short high spike");
  expect_event(sb_presence_step(&state, 0, 80, 1, 200, 30000, 1000), SB_EVT_NONE, "spike ends");
  expect_event(sb_presence_step(&state, 0, 1000, 1, 200, 30000, 1000), SB_EVT_CLEAR, "settled low level is what gets announced");
}

static void test_edge_after_warmup_emits_once(void) {
  SbPresence state;
  sb_presence_init(&state, 1, 0);
  expect_event(sb_presence_step(&state, 1, 1000, 1, 200, 30000, 1000), SB_EVT_APPROACH, "initial approach");
  expect_event(sb_presence_step(&state, 0, 1100, 1, 200, 30000, 1000), SB_EVT_NONE, "clear is still bouncing");
  expect_event(sb_presence_step(&state, 0, 1300, 1, 200, 30000, 1000), SB_EVT_CLEAR, "clear after debounce");
  expect_event(sb_presence_step(&state, 0, 1400, 1, 200, 30000, 1000), SB_EVT_NONE, "clear does not repeat");
  expect_event(sb_presence_step(&state, 1, 1500, 1, 200, 30000, 1000), SB_EVT_NONE, "next approach is still bouncing");
  expect_event(sb_presence_step(&state, 1, 1700, 1, 200, 30000, 1000), SB_EVT_APPROACH, "approach after debounce");
}

static void test_heartbeat_during_warmup_and_priority(void) {
  SbPresence state;
  sb_presence_init(&state, 1, 0);
  expect_event(sb_presence_step(&state, 1, 29999, 1, 200, 30000, 60000), SB_EVT_NONE, "just before the first heartbeat");
  expect_event(sb_presence_step(&state, 1, 30000, 1, 200, 30000, 60000), SB_EVT_HEARTBEAT, "heartbeat during warmup");
  expect_event(sb_presence_step(&state, 1, 60000, 1, 200, 30000, 60000), SB_EVT_APPROACH, "presence wins when both are due");
  expect_event(sb_presence_step(&state, 1, 60000, 1, 200, 30000, 60000), SB_EVT_HEARTBEAT, "heartbeat follows on the next step");
}

static void test_zero_warmup_emits_after_debounce(void) {
  SbPresence state;
  sb_presence_init(&state, 1, 0);
  expect_event(sb_presence_step(&state, 1, 199, 1, 200, 30000, 0), SB_EVT_NONE, "warmup disabled still debounces");
  expect_event(sb_presence_step(&state, 1, 200, 1, 200, 30000, 0), SB_EVT_APPROACH, "emit when warmup is off");
}

static void test_active_low(void) {
  SbPresence state;
  sb_presence_init(&state, 0, 0);
  expect_event(sb_presence_step(&state, 0, 200, 0, 200, 30000, 0), SB_EVT_APPROACH, "low is approach when active_high is 0");
  expect_event(sb_presence_step(&state, 1, 400, 0, 200, 30000, 0), SB_EVT_NONE, "high edge is still inside debounce");
  expect_event(sb_presence_step(&state, 1, 600, 0, 200, 30000, 0), SB_EVT_CLEAR, "high is clear when active_high is 0");
}

static void test_millis_wrap(void) {
  SbPresence state;
  const uint32_t start = 0xfffffff0u;
  sb_presence_init(&state, 0, start);
  expect_event(sb_presence_step(&state, 1, start + 10u, 1, 200, 60000, 0), SB_EVT_NONE, "edge just before wrap");
  expect_event(sb_presence_step(&state, 1, start + 10u + 200u, 1, 200, 60000, 0), SB_EVT_APPROACH, "debounce across millis wrap");
}

int main(void) {
  test_warmup_holds_a_high_pin();
  test_warmup_holds_a_low_pin();
  test_glitch_during_warmup_does_not_stick();
  test_edge_after_warmup_emits_once();
  test_heartbeat_during_warmup_and_priority();
  test_zero_warmup_emits_after_debounce();
  test_active_low();
  test_millis_wrap();
  if (failures) {
    fprintf(stderr, "%d failure(s)\n", failures);
    return 1;
  }
  return 0;
}
