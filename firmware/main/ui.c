#include "ui.h"

#include <stdio.h>
#include <string.h>

LV_FONT_DECLARE(hd_mono11);
LV_FONT_DECLARE(hd_mono12);
LV_FONT_DECLARE(hd_mono14b);
LV_FONT_DECLARE(hd_mono24b);

#define W 320
#define H 240
#define PAD 10
#define WARN_PCT 80

#define C_BG 0x07120d
#define C_GREEN 0x5dffa0
#define C_DIM 0x3aa56a
#define C_LIGHT 0xd8ffe8
#define C_AMBER 0xffc45d
#define C_AMBER_DIM 0xa8803a
#define C_RED 0xff6b5d
#define C_TRACK 0x143024

static const char *const TITLES[] = {"ГОТОВ", "СЛУШАЮ", "РАБОТАЮ", "ГОВОРЮ", "ОСТАНОВЛЕН", "НЕТ СВЯЗИ"};
static const uint8_t WAVE_H[8] = {14, 34, 48, 26, 40, 18, 30, 10};

static struct {
    lv_obj_t *icon, *title, *ctx, *bar_track, *bar_fill, *task;
    lv_obj_t *feed_icon[HD_FEED_MAX], *feed[HD_FEED_MAX];
    lv_obj_t *foot_l, *foot_r, *big, *sub, *answer, *heard;
    lv_obj_t *wave[8];
} ui;

static lv_obj_t *box(lv_obj_t *parent, int x, int y, int w, int h, uint32_t color) {
    lv_obj_t *o = lv_obj_create(parent);
    lv_obj_remove_flag(o, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_set_pos(o, x, y);
    lv_obj_set_size(o, w, h);
    lv_obj_set_style_bg_color(o, lv_color_hex(color), 0);
    lv_obj_set_style_bg_opa(o, LV_OPA_COVER, 0);
    lv_obj_set_style_border_width(o, 0, 0);
    lv_obj_set_style_radius(o, 0, 0);
    lv_obj_set_style_pad_all(o, 0, 0);
    return o;
}

static lv_obj_t *text(lv_obj_t *parent, int x, int y, int w, const lv_font_t *font, uint32_t color,
                      lv_text_align_t align, lv_label_long_mode_t mode) {
    lv_obj_t *l = lv_label_create(parent);
    lv_obj_set_pos(l, x, y);
    lv_obj_set_width(l, w);
    lv_label_set_long_mode(l, mode);
    lv_obj_set_style_text_font(l, font, 0);
    lv_obj_set_style_text_color(l, lv_color_hex(color), 0);
    lv_obj_set_style_text_align(l, align, 0);
    lv_label_set_text(l, "");
    return l;
}

static void show(lv_obj_t *o, bool on) {
    if (on) lv_obj_remove_flag(o, LV_OBJ_FLAG_HIDDEN);
    else lv_obj_add_flag(o, LV_OBJ_FLAG_HIDDEN);
}

static void color_of(lv_obj_t *label, uint32_t c) { lv_obj_set_style_text_color(label, lv_color_hex(c), 0); }

void ui_init(lv_obj_t *screen) {
    memset(&ui, 0, sizeof ui);
    lv_obj_remove_flag(screen, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_set_style_bg_color(screen, lv_color_hex(C_BG), 0);
    lv_obj_set_style_bg_opa(screen, LV_OPA_COVER, 0);

    ui.icon = box(screen, PAD, 10, 10, 10, C_GREEN);
    ui.title = text(screen, PAD + 15, 8, 150, &hd_mono14b, C_GREEN, LV_TEXT_ALIGN_LEFT, LV_LABEL_LONG_CLIP);
    ui.ctx = text(screen, 130, 9, W - PAD - 130, &hd_mono12, C_DIM, LV_TEXT_ALIGN_RIGHT, LV_LABEL_LONG_CLIP);
    ui.bar_track = box(screen, PAD, 30, W - 2 * PAD, 6, C_TRACK);
    ui.bar_fill = box(screen, PAD, 30, 0, 6, C_GREEN);
    ui.task = text(screen, PAD, 45, W - 2 * PAD, &hd_mono12, C_LIGHT, LV_TEXT_ALIGN_LEFT, LV_LABEL_LONG_CLIP);
    for (int i = 0; i < HD_FEED_MAX; i++) {
        ui.feed_icon[i] = text(screen, PAD, 66 + i * 19, 12, &hd_mono12, C_DIM, LV_TEXT_ALIGN_LEFT, LV_LABEL_LONG_CLIP);
        ui.feed[i] = text(screen, PAD + 14, 66 + i * 19, W - 2 * PAD - 14, &hd_mono12, C_DIM, LV_TEXT_ALIGN_LEFT,
                          LV_LABEL_LONG_CLIP);
    }
    ui.foot_l = text(screen, PAD, 222, 190, &hd_mono11, C_DIM, LV_TEXT_ALIGN_LEFT, LV_LABEL_LONG_CLIP);
    ui.foot_r = text(screen, 200, 222, W - PAD - 200, &hd_mono11, C_DIM, LV_TEXT_ALIGN_RIGHT, LV_LABEL_LONG_CLIP);
    ui.big = text(screen, 0, 78, W, &hd_mono24b, C_GREEN, LV_TEXT_ALIGN_CENTER, LV_LABEL_LONG_CLIP);
    ui.sub = text(screen, PAD, 116, W - 2 * PAD, &hd_mono12, C_DIM, LV_TEXT_ALIGN_CENTER, LV_LABEL_LONG_CLIP);
    ui.answer = text(screen, PAD, 66, W - 2 * PAD, &hd_mono12, C_LIGHT, LV_TEXT_ALIGN_LEFT, LV_LABEL_LONG_WRAP);
    lv_obj_set_height(ui.answer, 148);
    ui.heard = text(screen, PAD, 128, W - 2 * PAD, &hd_mono12, C_LIGHT, LV_TEXT_ALIGN_CENTER, LV_LABEL_LONG_WRAP);
    lv_obj_set_height(ui.heard, 90);
    for (int i = 0; i < 8; i++) ui.wave[i] = box(screen, 114 + i * 12, 92 - WAVE_H[i] / 2, 7, WAVE_H[i], C_GREEN);
}

static void set_icon(hd_state_t st, uint32_t color) {
    lv_obj_set_style_bg_color(ui.icon, lv_color_hex(color), 0);
    lv_obj_set_style_border_color(ui.icon, lv_color_hex(color), 0);
    bool ring = st == ST_LISTENING, square = st == ST_STOPPED || st == ST_ERROR;
    lv_obj_set_style_radius(ui.icon, square ? 0 : LV_RADIUS_CIRCLE, 0);
    lv_obj_set_style_border_width(ui.icon, ring ? 2 : 0, 0);
    lv_obj_set_style_bg_opa(ui.icon, ring ? LV_OPA_TRANSP : LV_OPA_COVER, 0);
}

static void mmss(char *buf, size_t n, uint32_t s) { snprintf(buf, n, "%02u:%02u", (unsigned) (s / 60), (unsigned) (s % 60)); }

static void hide_body(void) {
    show(ui.task, false);
    for (int i = 0; i < HD_FEED_MAX; i++) {
        show(ui.feed_icon[i], false);
        show(ui.feed[i], false);
    }
    show(ui.foot_l, false);
    show(ui.foot_r, false);
    show(ui.big, false);
    show(ui.sub, false);
    show(ui.answer, false);
    show(ui.heard, false);
    for (int i = 0; i < 8; i++) show(ui.wave[i], false);
}

static void header(hd_state_t st, bool has_ctx, uint32_t used, uint32_t max, uint8_t pct) {
    bool warn = has_ctx && pct >= WARN_PCT;
    uint32_t main_c = warn ? C_AMBER : C_GREEN;
    uint32_t title_c = (st == ST_STOPPED || st == ST_ERROR) ? C_RED : main_c;
    char buf[64];
    set_icon(st, title_c);
    lv_label_set_text(ui.title, TITLES[st]);
    color_of(ui.title, title_c);
    if (has_ctx) snprintf(buf, sizeof buf, "контекст %u%% · %uk/%uk", pct, (unsigned) ((used + 500) / 1000), (unsigned) ((max + 500) / 1000));
    else snprintf(buf, sizeof buf, "контекст —");
    lv_label_set_text(ui.ctx, buf);
    color_of(ui.ctx, warn ? C_AMBER : C_DIM);
    int track = W - 2 * PAD;
    lv_obj_set_width(ui.bar_fill, has_ctx ? (track * pct + 50) / 100 : 0);
    lv_obj_set_style_bg_color(ui.bar_fill, lv_color_hex(main_c), 0);
}

void ui_show(const hd_snapshot_t *s) {
    bool warn = s->has_ctx && s->ctx_pct >= WARN_PCT;
    uint32_t dim = warn ? C_AMBER_DIM : C_DIM, main_c = warn ? C_AMBER : C_GREEN;
    char buf[160], t[8];
    header(s->state, s->has_ctx, s->ctx_used, s->ctx_max, s->ctx_pct);
    hide_body();

    switch (s->state) {
    case ST_WORKING:
    case ST_SPEAKING:
        if (s->task[0]) {
            snprintf(buf, sizeof buf, "Задание: %s", s->task);
            lv_label_set_text(ui.task, buf);
            color_of(ui.task, warn ? 0xffe9c2 : C_LIGHT);
            show(ui.task, true);
        }
        mmss(t, sizeof t, s->elapsed);
        if (s->state == ST_WORKING) {
            for (int i = 0; i < s->feed_n; i++) {
                const hd_feed_t *f = &s->feed[i];
                uint32_t c = f->s == 'r' ? main_c : (f->s == 'e' ? C_RED : dim);
                snprintf(buf, sizeof buf, "%-10s %s", f->tool, f->text);
                lv_label_set_text(ui.feed[i], buf);
                lv_label_set_text(ui.feed_icon[i], f->s == 'r' ? ">" : (f->s == 'e' ? "x" : "+"));
                color_of(ui.feed[i], c);
                color_of(ui.feed_icon[i], c);
                show(ui.feed[i], true);
                show(ui.feed_icon[i], true);
            }
            snprintf(buf, sizeof buf, "шаг %u · %s", s->step, t);
        } else {
            lv_label_set_text(ui.answer, s->text);
            show(ui.answer, true);
            snprintf(buf, sizeof buf, "%u шагов · %s", s->step, t);
        }
        lv_label_set_text(ui.foot_l, buf);
        color_of(ui.foot_l, dim);
        lv_label_set_text(ui.foot_r, "«Гермес, стоп»");
        color_of(ui.foot_r, dim);
        show(ui.foot_l, true);
        show(ui.foot_r, true);
        break;
    case ST_LISTENING:
        for (int i = 0; i < 8; i++) {
            lv_obj_set_style_bg_color(ui.wave[i], lv_color_hex(main_c), 0);
            show(ui.wave[i], true);
        }
        lv_label_set_text(ui.heard, s->text);
        show(ui.heard, true);
        break;
    case ST_IDLE:
        lv_label_set_text(ui.big, "ГЕРМЕС");
        color_of(ui.big, main_c);
        lv_obj_set_style_text_font(ui.big, &hd_mono24b, 0);
        lv_obj_set_y(ui.big, 78);
        lv_label_set_text(ui.sub, "скажи «Эй, Гермес»");
        color_of(ui.sub, dim);
        lv_obj_set_y(ui.sub, 116);
        show(ui.big, true);
        show(ui.sub, true);
        if (s->last[0]) {
            snprintf(buf, sizeof buf, "последнее: %s", s->last);
            lv_label_set_text(ui.foot_l, buf);
            lv_obj_set_width(ui.foot_l, W - 2 * PAD);
            color_of(ui.foot_l, dim);
            show(ui.foot_l, true);
        }
        break;
    case ST_STOPPED:
    case ST_ERROR:
        lv_label_set_text(ui.big, s->state == ST_STOPPED ? "ПРЕРВАНО" : "HERMES НЕ ОТВЕЧАЕТ");
        lv_obj_set_style_text_font(ui.big, s->state == ST_STOPPED ? &hd_mono24b : &hd_mono14b, 0);
        color_of(ui.big, C_RED);
        lv_obj_set_y(ui.big, 80);
        lv_label_set_text(ui.sub, s->last);
        color_of(ui.sub, dim);
        lv_obj_set_y(ui.sub, 114);
        show(ui.big, true);
        show(ui.sub, true);
        break;
    }
    if (s->state != ST_IDLE) lv_obj_set_width(ui.foot_l, 190);
}

void ui_show_no_link(void) {
    header(ST_ERROR, false, 0, 0, 0);
    hide_body();
    lv_label_set_text(ui.big, "НЕТ СВЯЗИ С ПК");
    lv_obj_set_style_text_font(ui.big, &hd_mono14b, 0);
    color_of(ui.big, C_RED);
    lv_obj_set_y(ui.big, 80);
    lv_label_set_text(ui.sub, "запусти программу-мост на ПК");
    color_of(ui.sub, C_DIM);
    lv_obj_set_y(ui.sub, 114);
    show(ui.big, true);
    show(ui.sub, true);
}
