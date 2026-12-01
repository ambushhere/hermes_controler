#include "input.h"

static bool down;
static bool hold_fired;
static bool releasing;       /* касание пропало, но ещё не подтверждено, что палец убран */
static uint32_t t0;          /* начало касания */
static uint32_t up_at;       /* момент, когда касание пропало */

void input_reset(void) {
    down = false;
    hold_fired = false;
    releasing = false;
    t0 = 0;
    up_at = 0;
}

hd_input_t input_feed(bool touched, uint32_t now_ms) {
    /* Тач-контроллер при нажатии пальцем мигает: касание на миг пропадает. Отпусканием считается
     * только разрыв не короче HD_RELEASE_MS, иначе одно касание давало бы несколько tap.
     * Беззнаковая разность переживает переполнение счётчика. */
    if (touched) {
        if (!down) {
            down = true;
            hold_fired = false;
            releasing = false;
            t0 = now_ms;
            return IN_NONE;
        }
        releasing = false;                /* разрыв оказался миганием: касание продолжается */
        if (!hold_fired && (uint32_t) (now_ms - t0) >= HD_HOLD_MS) {
            hold_fired = true;
            return IN_HOLD;
        }
        return IN_NONE;
    }
    if (!down) return IN_NONE;
    if (!releasing) {
        releasing = true;
        up_at = now_ms;
    }
    if ((uint32_t) (now_ms - up_at) < HD_RELEASE_MS) return IN_NONE;
    down = false;
    releasing = false;
    if (hold_fired || (uint32_t) (up_at - t0) < HD_DEBOUNCE_MS) return IN_NONE;
    return IN_TAP;
}
