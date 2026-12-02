#include "ask_logic.h"

#include <string.h>

hd_rect_t hd_ask_button(int n, int i) {
    hd_rect_t r = {0, HD_ASK_BTN_Y, 0, HD_ASK_BTN_H};
    if (n < 1 || n > HD_CHOICES_MAX || i < 0 || i >= n) return r;
    int span = HD_ASK_W - 2 * HD_ASK_PAD - HD_ASK_BTN_GAP * (n - 1);
    r.w = span / n;
    r.x = HD_ASK_PAD + i * (r.w + HD_ASK_BTN_GAP);
    return r;
}

int hd_ask_button_at(int n, int x, int y) {
    if (n < 1 || n > HD_CHOICES_MAX || x < 0 || x >= HD_ASK_W) return -1;
    if (y < HD_ASK_BTN_Y - HD_ASK_HIT_SLOP || y >= HD_ASK_BTN_Y + HD_ASK_BTN_H + HD_ASK_HIT_SLOP) return -1;
    for (int i = 0; i < n; i++) {
        hd_rect_t r = hd_ask_button(n, i);
        int right = i == n - 1 ? HD_ASK_W : r.x + r.w + HD_ASK_BTN_GAP / 2;
        if (x < right) return i;
    }
    return -1;
}

void hd_ask_tap_reset(hd_ask_tap_t *st) {
    memset(st, 0, sizeof *st);
    st->idx = -1;
}

static bool locked(const hd_ask_tap_t *st, const hd_ask_t *a, uint32_t now_ms) {
    return st->idx >= 0 && strcmp(st->id, a->id) == 0 && (uint32_t) (now_ms - st->at) < HD_ASK_RETRY_MS;
}

int hd_ask_tap(hd_ask_tap_t *st, const hd_ask_t *a, int x, int y, uint32_t now_ms) {
    if (!a->has || a->choice_n == 0 || locked(st, a, now_ms)) return -1;
    int i = hd_ask_button_at(a->choice_n, x, y);
    if (i < 0) return -1;
    strncpy(st->id, a->id, sizeof st->id - 1);
    st->id[sizeof st->id - 1] = 0;
    st->idx = i;
    st->at = now_ms;
    return i;
}

int hd_ask_pending(const hd_ask_tap_t *st, const hd_ask_t *a, uint32_t now_ms) {
    return a->has && locked(st, a, now_ms) ? st->idx : -1;
}
