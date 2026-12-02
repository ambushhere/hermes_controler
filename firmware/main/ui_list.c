/* Тема «Диспетчер» (sketches/002-screen-redesign, вариант B).
 *
 * Сверху выбранная сессия: живой индикатор состояния, название, контекст. Посередине её шаги
 * человеческим языком («Правлю файл · ui.c»), волна микрофона или ответ. Внизу список всех сессий.
 * Анимации крутит таймер LVGL (25 кадров/с); снимок от моста только меняет раскладку и тексты. */
#include "ui_themes.h"

#include <stdio.h>
#include <string.h>

#include "audio_io.h"

LV_FONT_DECLARE(hd_mono11);
LV_FONT_DECLARE(hd_mono12);
LV_FONT_DECLARE(hd_mono14b);
LV_FONT_DECLARE(hd_mono24b);

#define W 320
#define H 240
#define PAD 12
#define WARN_PCT 80
#define BODY_Y 56
#define ROW_H 17
#define SROW_H 19
#define BARS 24
#define SPIN 8
#define IND_X 20
#define IND_Y 17
#define FRAME_MS 40
#define META_X 126       /* правее самого длинного заголовка: «ОСТАНОВЛЕН», «LISTENING» */

#define C_BG 0x07120d
#define C_GREEN 0x5dffa0
#define C_DIM 0x3aa56a
#define C_LIGHT 0xd8ffe8
#define C_AMBER 0xffc45d
#define C_AMBER_DIM 0xa8803a
#define C_RED 0xff6b5d
#define C_TRACK 0x143024
#define C_SEL 0x0c2a1c

static struct {
    lv_obj_t *spin[SPIN], *pulse, *core, *sbar[3];
    lv_obj_t *title, *meta, *name, *bar_track, *bar_fill;
    lv_obj_t *row_bg[HD_FEED_MAX], *mark[HD_FEED_MAX], *act[HD_FEED_MAX], *det[HD_FEED_MAX];
    lv_obj_t *wave[BARS], *heard, *answer, *hint, *last, *big, *sub, *foot;
    lv_obj_t *divider, *sess_head, *srow_bg[HD_SESS_MAX], *sdot[HD_SESS_MAX], *sname[HD_SESS_MAX], *sact[HD_SESS_MAX];
    hd_state_t st;
    bool link;
    bool active;
    lv_obj_t *root;
    int run_row;
    uint8_t sess_n;
    bool sess_busy[HD_SESS_MAX];
    int wave_y;
    uint8_t hist[BARS];
    uint32_t last_push;
} ui;

/* ---- конструкторы -------------------------------------------------------------------------- */
static lv_obj_t *box(lv_obj_t *parent, int x, int y, int w, int h, uint32_t color) {
    lv_obj_t *o = lv_obj_create(parent);
    lv_obj_remove_flag(o, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_remove_flag(o, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_set_pos(o, x, y);
    lv_obj_set_size(o, w, h);
    lv_obj_set_style_bg_color(o, lv_color_hex(color), 0);
    lv_obj_set_style_bg_opa(o, LV_OPA_COVER, 0);
    lv_obj_set_style_border_width(o, 0, 0);
    lv_obj_set_style_radius(o, 0, 0);
    lv_obj_set_style_pad_all(o, 0, 0);
    return o;
}

static lv_obj_t *dot(lv_obj_t *parent, int cx, int cy, int d, uint32_t color) {
    lv_obj_t *o = box(parent, cx - d / 2, cy - d / 2, d, d, color);
    lv_obj_set_style_radius(o, LV_RADIUS_CIRCLE, 0);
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
    /* однострочные метки: без высоты LONG_DOT/CLIP переносят длинный текст на следующую строку поверх соседей */
    if (mode != LV_LABEL_LONG_WRAP) lv_obj_set_height(l, lv_font_get_line_height(font));
    lv_label_set_text(l, "");
    return l;
}

static void show(lv_obj_t *o, bool on) {
    if (on) lv_obj_remove_flag(o, LV_OBJ_FLAG_HIDDEN);
    else lv_obj_add_flag(o, LV_OBJ_FLAG_HIDDEN);
}

static void color_of(lv_obj_t *label, uint32_t c) { lv_obj_set_style_text_color(label, lv_color_hex(c), 0); }
static void fill_of(lv_obj_t *o, uint32_t c) { lv_obj_set_style_bg_color(o, lv_color_hex(c), 0); }
static void opa_of(lv_obj_t *o, int opa) { lv_obj_set_style_bg_opa(o, (lv_opa_t) (opa < 0 ? 0 : opa > 255 ? 255 : opa), 0); }

static void place(lv_obj_t *o, int cx, int cy, int d) {
    lv_obj_set_size(o, d, d);
    lv_obj_set_pos(o, cx - d / 2, cy - d / 2);
}

/* 0..span..0: треугольная волна для пульсаций */
static int tri(uint32_t t, int period, int span) {
    int p = (int) (t % (uint32_t) period);
    int half = period / 2;
    return (p < half ? p : period - p) * span / half;
}

static void anim_cb(lv_timer_t *timer);

void ui_list_init(lv_obj_t *parent) {
    memset(&ui, 0, sizeof ui);
    ui.run_row = -1;
    lv_obj_t *screen = ui.root = box(parent, 0, 0, W, H, C_BG);

    ui.pulse = dot(screen, IND_X, IND_Y, 18, C_GREEN);
    for (int i = 0; i < SPIN; i++) {
        int a = i * 360 / SPIN;
        int x = IND_X + lv_trigo_cos((int16_t) a) * 7 / LV_TRIGO_SIN_MAX;
        int y = IND_Y + lv_trigo_sin((int16_t) a) * 7 / LV_TRIGO_SIN_MAX;
        ui.spin[i] = dot(screen, x, y, 4, C_GREEN);
    }
    for (int i = 0; i < 3; i++) ui.sbar[i] = box(screen, IND_X - 7 + i * 5, IND_Y - 2, 3, 4, C_GREEN);
    ui.core = dot(screen, IND_X, IND_Y, 9, C_GREEN);

    ui.title = text(screen, 34, 8, 140, &hd_mono14b, C_GREEN, LV_TEXT_ALIGN_LEFT, LV_LABEL_LONG_CLIP);
    ui.meta = text(screen, META_X, 10, W - PAD - META_X, &hd_mono11, C_DIM, LV_TEXT_ALIGN_RIGHT, LV_LABEL_LONG_CLIP);
    ui.name = text(screen, PAD, 28, W - 2 * PAD, &hd_mono12, C_LIGHT, LV_TEXT_ALIGN_LEFT, LV_LABEL_LONG_DOT);
    ui.bar_track = box(screen, PAD, 46, W - 2 * PAD, 4, C_TRACK);
    ui.bar_fill = box(screen, PAD, 46, 0, 4, C_GREEN);

    for (int i = 0; i < HD_FEED_MAX; i++) {
        int y = BODY_Y + i * ROW_H;
        ui.row_bg[i] = box(screen, 8, y - 2, W - 16, ROW_H - 1, C_GREEN);
        ui.mark[i] = dot(screen, PAD + 3, y + 7, 6, C_DIM);
        ui.act[i] = text(screen, PAD + 12, y, 150, &hd_mono12, C_DIM, LV_TEXT_ALIGN_LEFT, LV_LABEL_LONG_CLIP);
        ui.det[i] = text(screen, 166, y + 1, W - PAD - 166, &hd_mono11, C_DIM, LV_TEXT_ALIGN_RIGHT, LV_LABEL_LONG_DOT);
    }
    for (int i = 0; i < BARS; i++) ui.wave[i] = box(screen, 16 + i * 12, 80, 7, 4, C_GREEN);
    ui.heard = text(screen, PAD, 110, W - 2 * PAD, &hd_mono12, C_LIGHT, LV_TEXT_ALIGN_CENTER, LV_LABEL_LONG_WRAP);
    ui.answer = text(screen, PAD, BODY_Y + 2, W - 2 * PAD, &hd_mono12, C_LIGHT, LV_TEXT_ALIGN_LEFT, LV_LABEL_LONG_WRAP);
    ui.hint = text(screen, PAD, 62, W - 2 * PAD, &hd_mono12, C_DIM, LV_TEXT_ALIGN_CENTER, LV_LABEL_LONG_CLIP);
    ui.last = text(screen, PAD, 82, W - 2 * PAD, &hd_mono11, C_DIM, LV_TEXT_ALIGN_CENTER, LV_LABEL_LONG_DOT);
    ui.big = text(screen, 0, 78, W, &hd_mono24b, C_GREEN, LV_TEXT_ALIGN_CENTER, LV_LABEL_LONG_CLIP);
    ui.sub = text(screen, PAD, 116, W - 2 * PAD, &hd_mono12, C_DIM, LV_TEXT_ALIGN_CENTER, LV_LABEL_LONG_DOT);
    ui.foot = text(screen, PAD, 222, W - 2 * PAD, &hd_mono11, C_DIM, LV_TEXT_ALIGN_RIGHT, LV_LABEL_LONG_CLIP);

    ui.divider = box(screen, PAD, 150, W - 2 * PAD, 1, C_TRACK);
    ui.sess_head = text(screen, PAD, 153, 100, &hd_mono11, C_DIM, LV_TEXT_ALIGN_LEFT, LV_LABEL_LONG_CLIP);
        for (int i = 0; i < HD_SESS_MAX; i++) {
        int y = 170 + i * SROW_H;
        ui.srow_bg[i] = box(screen, 8, y - 3, W - 16, SROW_H - 2, C_SEL);
        ui.sdot[i] = dot(screen, PAD + 3, y + 6, 6, C_DIM);
        ui.sname[i] = text(screen, PAD + 12, y, 150, &hd_mono11, C_DIM, LV_TEXT_ALIGN_LEFT, LV_LABEL_LONG_DOT);
        ui.sact[i] = text(screen, 172, y, W - PAD - 172, &hd_mono11, C_DIM, LV_TEXT_ALIGN_RIGHT, LV_LABEL_LONG_DOT);
    }
    lv_timer_create(anim_cb, FRAME_MS, NULL);
}

/* ---- раскладка по снимку ------------------------------------------------------------------- */
static void mmss(char *buf, size_t n, uint32_t s) { snprintf(buf, n, "%02u:%02u", (unsigned) (s / 60), (unsigned) (s % 60)); }

static void hide_all(void) {
    for (int i = 0; i < SPIN; i++) show(ui.spin[i], false);
    for (int i = 0; i < 3; i++) show(ui.sbar[i], false);
    show(ui.pulse, false);
    show(ui.name, false);
    for (int i = 0; i < HD_FEED_MAX; i++) {
        show(ui.row_bg[i], false);
        show(ui.mark[i], false);
        show(ui.act[i], false);
        show(ui.det[i], false);
    }
    for (int i = 0; i < BARS; i++) show(ui.wave[i], false);
    show(ui.heard, false);
    show(ui.answer, false);
    show(ui.hint, false);
    show(ui.last, false);
    show(ui.big, false);
    show(ui.sub, false);
    show(ui.foot, false);
    show(ui.divider, false);
    show(ui.sess_head, false);
    for (int i = 0; i < HD_SESS_MAX; i++) {
        show(ui.srow_bg[i], false);
        show(ui.sdot[i], false);
        show(ui.sname[i], false);
        show(ui.sact[i], false);
    }
    ui.run_row = -1;
    ui.sess_n = 0;
}

static void indicator(hd_state_t st, uint32_t c) {
    bool square = st == ST_STOPPED || st == ST_ERROR;
    fill_of(ui.core, c);
    fill_of(ui.pulse, c);
    lv_obj_set_style_radius(ui.core, square ? 0 : LV_RADIUS_CIRCLE, 0);
    place(ui.core, IND_X, IND_Y, square ? 10 : 9);
    show(ui.core, st != ST_WORKING && st != ST_SPEAKING);
    if (st == ST_WORKING)
        for (int i = 0; i < SPIN; i++) {
            fill_of(ui.spin[i], c);
            show(ui.spin[i], true);
        }
    if (st == ST_SPEAKING)
        for (int i = 0; i < 3; i++) {
            fill_of(ui.sbar[i], c);
            show(ui.sbar[i], true);
        }
    if (st == ST_LISTENING) {
        opa_of(ui.pulse, 70);
        show(ui.pulse, true);
    }
}

static void big_message(const char *big, const lv_font_t *font, uint32_t c, const char *sub, int top, int bottom) {
    int mid = (top + bottom) / 2;
    lv_label_set_text(ui.big, big);
    lv_obj_set_style_text_font(ui.big, font, 0);
    color_of(ui.big, c);
    lv_obj_set_y(ui.big, mid - 24);
    lv_label_set_text(ui.sub, sub);
    lv_obj_set_y(ui.sub, mid + 8);
    show(ui.big, true);
    show(ui.sub, sub[0] != 0);
}

static void sessions(const hd_snapshot_t *s, int top) {
    lv_obj_set_y(ui.divider, top);
    lv_obj_set_y(ui.sess_head, top + 3);
    lv_label_set_text(ui.sess_head, hd_str()->sessions);
    show(ui.divider, true);
    show(ui.sess_head, true);
    ui.sess_n = s->sess_n;
    for (int i = 0; i < s->sess_n; i++) {
        const hd_sess_t *r = &s->sess[i];
        int y = top + 20 + i * SROW_H;
        bool busy = r->s == ST_WORKING, live = busy || r->s == ST_LISTENING || r->s == ST_SPEAKING;
        bool bad = r->s == ST_STOPPED || r->s == ST_ERROR;
        char buf[96];
        ui.sess_busy[i] = busy;
        lv_obj_set_y(ui.srow_bg[i], y - 3);
        place(ui.sdot[i], PAD + 3, y + 6, 6);
        lv_obj_set_y(ui.sname[i], y);
        lv_obj_set_y(ui.sact[i], y);
        fill_of(ui.sdot[i], bad ? C_RED : live ? C_GREEN : C_DIM);
        opa_of(ui.sdot[i], live ? 255 : 150);
        lv_label_set_text(ui.sname[i], r->t[0] ? r->t : hd_str()->untitled);
        color_of(ui.sname[i], r->sel ? C_LIGHT : C_DIM);
        if (busy && r->n) snprintf(buf, sizeof buf, "%s · %u", r->a[0] ? r->a : hd_str()->row_working, r->n);
        else snprintf(buf, sizeof buf, "%s", r->a);
        lv_label_set_text(ui.sact[i], buf);
        color_of(ui.sact[i], live ? C_GREEN : bad ? C_RED : C_DIM);
        show(ui.srow_bg[i], r->sel);
        show(ui.sdot[i], true);
        show(ui.sname[i], true);
        show(ui.sact[i], true);
    }
}

void ui_list_show(const hd_snapshot_t *s) {
    bool warn = s->has_ctx && s->ctx_pct >= WARN_PCT;
    uint32_t dim = warn ? C_AMBER_DIM : C_DIM, main_c = warn ? C_AMBER : C_GREEN;
    uint32_t head_c = (s->state == ST_STOPPED || s->state == ST_ERROR) ? C_RED : s->state == ST_IDLE ? dim : main_c;
    const hd_strings_t *L = hd_str();
    char buf[160], t[8];
    hide_all();
    ui.link = true;
    ui.st = s->state;

    /* шапка */
    indicator(s->state, head_c);
    lv_label_set_text(ui.title, L->title[s->state]);
    color_of(ui.title, head_c);
    mmss(t, sizeof t, s->elapsed);
    if (s->state == ST_WORKING || s->state == ST_SPEAKING)
        if (s->has_ctx) snprintf(buf, sizeof buf, L->meta_step_ctx, t, s->step, s->ctx_pct);
        else snprintf(buf, sizeof buf, L->meta_step, t, s->step);
    else if (s->has_ctx)
        snprintf(buf, sizeof buf, L->meta_ctx, s->ctx_pct, (unsigned) ((s->ctx_used + 500) / 1000),
                 (unsigned) ((s->ctx_max + 500) / 1000));
    else
        snprintf(buf, sizeof buf, "%s", L->meta_no_ctx);
    lv_label_set_text(ui.meta, buf);
    color_of(ui.meta, warn ? C_AMBER : C_DIM);
    const char *name = s->title[0] ? s->title : s->task;
    if (name[0]) {
        lv_label_set_text(ui.name, name);
        color_of(ui.name, warn ? 0xffe9c2 : C_LIGHT);
        show(ui.name, true);
    }
    lv_obj_set_width(ui.bar_fill, s->has_ctx ? ((W - 2 * PAD) * s->ctx_pct + 50) / 100 : 0);
    fill_of(ui.bar_fill, main_c);

    /* где кончается середина: список сессий показывается, когда их хотя бы две */
    int n_rows = s->sess_n >= 2 ? s->sess_n : 0;
    int sess_top = n_rows ? H - 4 - n_rows * SROW_H - 18 : H;
    int bottom = n_rows ? sess_top - 4 : 218;
    bool foot = n_rows == 0;

    switch (s->state) {
    case ST_WORKING: {
        int fit = (bottom - BODY_Y) / ROW_H;
        int k = s->feed_n < fit ? s->feed_n : fit;
        for (int j = 0; j < k; j++) {
            const hd_feed_t *f = &s->feed[s->feed_n - k + j];
            int y = BODY_Y + j * ROW_H;
            bool run = f->s == 'r', err = f->s == 'e';
            lv_obj_set_y(ui.row_bg[j], y - 2);
            lv_obj_set_y(ui.act[j], y);
            lv_obj_set_y(ui.det[j], y + 1);
            lv_obj_set_style_radius(ui.mark[j], err ? 0 : LV_RADIUS_CIRCLE, 0);
            place(ui.mark[j], PAD + 3, y + 7, run ? 7 : 5);
            fill_of(ui.mark[j], run ? main_c : err ? C_RED : dim);
            lv_label_set_text(ui.act[j], f->tool);
            lv_obj_set_style_text_font(ui.act[j], &hd_mono12, 0);
            color_of(ui.act[j], run ? C_LIGHT : err ? C_RED : dim);
            lv_label_set_text(ui.det[j], f->text);
            color_of(ui.det[j], run ? main_c : dim);
            fill_of(ui.row_bg[j], main_c);
            show(ui.row_bg[j], run);
            show(ui.mark[j], true);
            show(ui.act[j], true);
            show(ui.det[j], true);
            if (run) ui.run_row = j;
        }
        if (k == 0) {
            lv_label_set_text(ui.hint, L->thinking);
            lv_obj_set_y(ui.hint, BODY_Y + 6);
            show(ui.hint, true);
        }
        break;
    }
    case ST_SPEAKING:
        lv_label_set_text(ui.answer, s->text);
        lv_obj_set_height(ui.answer, bottom - BODY_Y - 2);
        show(ui.answer, true);
        break;
    case ST_LISTENING:
        ui.wave_y = BODY_Y + 22;
        for (int i = 0; i < BARS; i++) {
            fill_of(ui.wave[i], main_c);
            show(ui.wave[i], true);
        }
        lv_label_set_text(ui.heard, s->text[0] ? s->text : L->listen_list);
        color_of(ui.heard, s->text[0] ? C_LIGHT : dim);
        lv_obj_set_y(ui.heard, ui.wave_y + 24);
        lv_obj_set_height(ui.heard, bottom - ui.wave_y - 24);
        show(ui.heard, true);
        foot = false;
        break;
    case ST_IDLE:
        if (n_rows) {
            lv_label_set_text(ui.hint, L->wake_hint);
            lv_obj_set_y(ui.hint, BODY_Y + 8);
            show(ui.hint, true);
            if (s->last[0]) {
                snprintf(buf, sizeof buf, L->last, s->last);
                lv_label_set_text(ui.last, buf);
                lv_obj_set_y(ui.last, BODY_Y + 30);
                show(ui.last, true);
            }
        } else {
            big_message(L->brand, &hd_mono24b, main_c, L->wake_hint, BODY_Y, bottom);
            color_of(ui.sub, dim);
            if (s->last[0]) {
                snprintf(buf, sizeof buf, L->last, s->last);
                lv_label_set_text(ui.foot, buf);
                lv_obj_set_style_text_align(ui.foot, LV_TEXT_ALIGN_LEFT, 0);
                show(ui.foot, true);
            }
        }
        foot = false;
        break;
    case ST_STOPPED:
    case ST_ERROR:
        big_message(s->state == ST_STOPPED ? L->interrupted : L->no_hermes,
                    s->state == ST_STOPPED ? &hd_mono24b : &hd_mono14b, C_RED, s->last, BODY_Y, bottom);
        color_of(ui.sub, dim);
        foot = false;
        break;
    }
    if (foot) {
        lv_label_set_text(ui.foot, L->stop_hint_list);
        lv_obj_set_style_text_align(ui.foot, LV_TEXT_ALIGN_RIGHT, 0);
        color_of(ui.foot, dim);
        show(ui.foot, true);
    }
    if (n_rows) sessions(s, sess_top);
}

void ui_list_no_link(void) {
    hide_all();
    ui.link = false;
    ui.st = ST_ERROR;
    indicator(ST_ERROR, C_RED);
    lv_label_set_text(ui.title, hd_str()->title[ST_ERROR]);
    color_of(ui.title, C_RED);
    lv_label_set_text(ui.meta, "");
    lv_obj_set_width(ui.bar_fill, 0);
    big_message(hd_str()->no_link, &hd_mono14b, C_RED, hd_str()->no_link_sub_list, BODY_Y, 218);
    color_of(ui.sub, C_DIM);
}

void ui_list_set_active(bool on) {
    ui.active = on;
    show(ui.root, on);
}

/* ---- анимация ------------------------------------------------------------------------------ */
static void anim_cb(lv_timer_t *timer) {
    (void) timer;
    uint32_t now = lv_tick_get();
    if (!ui.link || !ui.active) return;
    switch (ui.st) {
    case ST_WORKING: {
        int head = (int) ((now / 90) % SPIN);                    /* бегущая «голова» спиннера */
        for (int i = 0; i < SPIN; i++) opa_of(ui.spin[i], 40 + ((i - head + SPIN) % SPIN) * 30);
        if (ui.run_row >= 0) opa_of(ui.row_bg[ui.run_row], 30 + tri(now, 1400, 60));
        break;
    }
    case ST_LISTENING: {
        uint8_t level = audio_io_mic_level();
        if (now - ui.last_push >= 70) {                          /* волна едет влево, справа свежий уровень */
            ui.last_push = now;
            memmove(ui.hist, ui.hist + 1, BARS - 1);
            ui.hist[BARS - 1] = level;
        }
        for (int i = 0; i < BARS; i++) {
            int h = 4 + ui.hist[i] * 36 / 100;
            lv_obj_set_height(ui.wave[i], h);
            lv_obj_set_y(ui.wave[i], ui.wave_y - h / 2);
            opa_of(ui.wave[i], 110 + ui.hist[i] * 145 / 100);
        }
        place(ui.pulse, IND_X, IND_Y, 10 + level * 12 / 100);
        break;
    }
    case ST_SPEAKING:
        for (int i = 0; i < 3; i++) {
            int v = lv_trigo_sin((int16_t) ((now / 3 + (uint32_t) i * 110) % 360));
            int h = 4 + (v < 0 ? -v : v) * 12 / LV_TRIGO_SIN_MAX;
            lv_obj_set_height(ui.sbar[i], h);
            lv_obj_set_y(ui.sbar[i], IND_Y - h / 2);
        }
        break;
    case ST_IDLE:
        place(ui.core, IND_X, IND_Y, 7 + tri(now, 3200, 5));        /* дыхание */
        break;
    default:
        break;
    }
    for (int i = 0; i < ui.sess_n; i++)
        if (ui.sess_busy[i]) opa_of(ui.sdot[i], 90 + tri(now + (uint32_t) i * 300, 1200, 165));
}
