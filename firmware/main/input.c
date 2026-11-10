#include "input.h"

static bool down;
static bool hold_fired;
static uint32_t t0;

void input_reset(void) {
    down = false;
    hold_fired = false;
    t0 = 0;
}

hd_input_t input_feed(bool touched, uint32_t now_ms) {
    uint32_t held = now_ms - t0;          /* беззнаковая разность переживает переполнение счётчика */
    if (touched) {
        if (!down) {
            down = true;
            hold_fired = false;
            t0 = now_ms;
            return IN_NONE;
        }
        if (!hold_fired && held >= HD_HOLD_MS) {
            hold_fired = true;
            return IN_HOLD;
        }
        return IN_NONE;
    }
    if (!down) return IN_NONE;
    down = false;
    if (hold_fired || held < HD_DEBOUNCE_MS) return IN_NONE;
    return IN_TAP;
}
