#include "input.h"

static bool down;
static bool hold_fired;
static bool releasing;       /* касание пропало, но ещё не подтверждено, что палец убран */
static uint32_t t0;          /* начало касания */
static uint32_t up_at;       /* момент, когда касание пропало */
static int x0, x_last;       /* координата начала и последняя; -1 - неизвестна */
static int px, py;           /* точка, где касание началось (первая известная) */
static bool moved;           /* палец ушёл дальше HD_SWIPE_PX: это свайп */

void input_reset(void) {
    down = false;
    hold_fired = false;
    releasing = false;
    t0 = 0;
    up_at = 0;
    x0 = x_last = -1;
    px = py = -1;
    moved = false;
}

bool input_press_point(int *x, int *y) {
    *x = px;
    *y = py;
    return px >= 0 && py >= 0;
}

hd_input_t input_feed(bool touched, uint32_t now_ms) { return input_feed_xy(touched, -1, now_ms); }

hd_input_t input_feed_xy(bool touched, int x, uint32_t now_ms) { return input_feed_pt(touched, x, -1, now_ms); }

hd_input_t input_feed_pt(bool touched, int x, int y, uint32_t now_ms) {
    /* Тач-контроллер при нажатии пальцем мигает: касание на миг пропадает. Отпусканием считается
     * только разрыв не короче HD_RELEASE_MS, иначе одно касание давало бы несколько tap.
     * Беззнаковая разность переживает переполнение счётчика. */
    if (touched) {
        if (!down) {
            down = true;
            hold_fired = false;
            releasing = false;
            moved = false;
            t0 = now_ms;
            x0 = x_last = x;
            px = x;
            py = y;
            return IN_NONE;
        }
        if ((px < 0 || py < 0) && x >= 0 && y >= 0) {      /* первый отсчёт пришёл без координат */
            px = x;
            py = y;
        }
        releasing = false;                /* разрыв оказался миганием: касание продолжается */
        if (x >= 0) {
            if (x0 < 0) x0 = x;
            x_last = x;
            if (x - x0 >= HD_SWIPE_PX || x0 - x >= HD_SWIPE_PX) moved = true;   /* ведёт пальцем - не hold */
        }
        if (!hold_fired && !moved && (uint32_t) (now_ms - t0) >= HD_HOLD_MS) {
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
    if (moved) return x_last < x0 ? IN_SWIPE_LEFT : IN_SWIPE_RIGHT;
    return IN_TAP;
}
