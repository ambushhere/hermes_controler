/* Тема «Орб» (sketches/002-screen-redesign, вариант A): один крупный анимированный персонаж,
 * по которому состояние видно с другого конца стола. Крупные шрифты (16/20/40 px).
 *
 * Простой - дышит и моргает; слушает - кольца расходятся, ядро и полоски идут за громкостью микрофона;
 * работает - крутится дуга, в центре номер шага, под орбом текущее действие; говорит - пляшут полосы.
 * Остальные сессии - точки сверху; если другая сессия работает, внизу её строка. Свайп меняет тему. */
#include "ui_themes.h"

#include <stdio.h>
#include <string.h>

#include "audio_io.h"

LV_FONT_DECLARE(hd_mono12);
LV_FONT_DECLARE(hd_mono16);
LV_FONT_DECLARE(hd_mono20b);
LV_FONT_DECLARE(hd_mono40b);

#define W 320
#define H 240
#define CX 160
#define CY 90
#define CORE 64
#define RINGS 3
#define HALOS 3
#define MBARS 5
#define SBARS 9
#define DOTS HD_SESS_MAX
#define FRAME_MS 40
#define WARN_PCT 80

#define C_BG 0x07120d
#define C_GREEN 0x5dffa0
#define C_DIM 0x3aa56a
#define C_LIGHT 0xd8ffe8
#define C_AMBER 0xffc45d
#define C_RED 0xff6b5d
#define C_TRACK 0x143024
#define C_SEL 0x0c2a1c

static struct {
    lv_obj_t *root;
    lv_obj_t *halo[HALOS], *ring[RINGS], *core, *eye[2], *lid, *mbar[MBARS], *sbar[SBARS], *arc, *glow;
    lv_obj_t *num, *num_sub, *main, *sub, *foot_l, *foot_r, *bar_track, *bar_fill;
    lv_obj_t *dot[DOTS], *strip, *strip_dot, *strip_text;
    hd_state_t st;
    bool link, active;
    uint32_t color;
    uint8_t dots_n;
    bool dot_busy[DOTS];
    uint8_t hist[MBARS];
    uint32_t last_push;
} o;

static lv_obj_t *box(lv_obj_t *parent, int x, int y, int w, int h, uint32_t color) {
    lv_obj_t *b = lv_obj_create(parent);
    lv_obj_remove_flag(b, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_remove_flag(b, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_set_pos(b, x, y);
    lv_obj_set_size(b, w, h);
    lv_obj_set_style_bg_color(b, lv_color_hex(color), 0);
    lv_obj_set_style_bg_opa(b, LV_OPA_COVER, 0);
    lv_obj_set_style_border_width(b, 0, 0);
    lv_obj_set_style_radius(b, 0, 0);
    lv_obj_set_style_pad_all(b, 0, 0);
    return b;
}

static lv_obj_t *circle(lv_obj_t *parent, int cx, int cy, int d, uint32_t color) {
    lv_obj_t *c = box(parent, cx - d / 2, cy - d / 2, d, d, color);
    lv_obj_set_style_radius(c, LV_RADIUS_CIRCLE, 0);
    return c;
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

static void show(lv_obj_t *x, bool on) {
    if (on) lv_obj_remove_flag(x, LV_OBJ_FLAG_HIDDEN);
    else lv_obj_add_flag(x, LV_OBJ_FLAG_HIDDEN);
}

static void fill(lv_obj_t *x, uint32_t c) { lv_obj_set_style_bg_color(x, lv_color_hex(c), 0); }
static void ink(lv_obj_t *l, uint32_t c) { lv_obj_set_style_text_color(l, lv_color_hex(c), 0); }
static void opa(lv_obj_t *x, int a) { lv_obj_set_style_bg_opa(x, (lv_opa_t) (a < 0 ? 0 : a > 255 ? 255 : a), 0); }

static void place(lv_obj_t *x, int cx, int cy, int d) {
    lv_obj_set_size(x, d, d);
    lv_obj_set_pos(x, cx - d / 2, cy - d / 2);
}

static int tri(uint32_t t, int period, int span) {
    int p = (int) (t % (uint32_t) period), half = period / 2;
    return (p < half ? p : period - p) * span / half;
}

static int wave(uint32_t t, int phase_deg, int speed) {      /* |sin| в 0..1000 */
    int v = lv_trigo_sin((int16_t) ((t / (uint32_t) speed + (uint32_t) phase_deg) % 360));
    return (v < 0 ? -v : v) * 1000 / LV_TRIGO_SIN_MAX;
}

static void anim_cb(lv_timer_t *timer);

void ui_orb_init(lv_obj_t *parent) {
    memset(&o, 0, sizeof o);
    o.root = box(parent, 0, 0, W, H, C_BG);
    lv_obj_t *r = o.root;
    for (int i = HALOS - 1; i >= 0; i--) {
        o.halo[i] = circle(r, CX, CY, CORE + 16 + i * 16, C_GREEN);
        opa(o.halo[i], 18 + (HALOS - 1 - i) * 14);
    }
    for (int i = 0; i < RINGS; i++) {
        o.ring[i] = circle(r, CX, CY, CORE, C_GREEN);
        opa(o.ring[i], 0);
        lv_obj_set_style_border_width(o.ring[i], 2, 0);
        lv_obj_set_style_border_color(o.ring[i], lv_color_hex(C_GREEN), 0);
    }
    o.glow = circle(r, CX, CY, CORE, C_GREEN);
    opa(o.glow, 30);

    o.arc = lv_arc_create(r);
    lv_obj_remove_flag(o.arc, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_remove_style(o.arc, NULL, LV_PART_KNOB);
    lv_obj_set_size(o.arc, 104, 104);
    lv_obj_set_pos(o.arc, CX - 52, CY - 52);
    lv_arc_set_bg_angles(o.arc, 0, 360);
    lv_arc_set_angles(o.arc, 0, 110);
    lv_obj_set_style_arc_width(o.arc, 7, LV_PART_MAIN);
    lv_obj_set_style_arc_width(o.arc, 7, LV_PART_INDICATOR);
    lv_obj_set_style_arc_color(o.arc, lv_color_hex(C_TRACK), LV_PART_MAIN);
    lv_obj_set_style_arc_color(o.arc, lv_color_hex(C_GREEN), LV_PART_INDICATOR);
    lv_obj_set_style_arc_rounded(o.arc, true, LV_PART_INDICATOR);
    lv_obj_set_style_bg_opa(o.arc, LV_OPA_TRANSP, 0);
    lv_obj_set_style_pad_all(o.arc, 0, 0);

    o.core = circle(r, CX, CY, CORE, C_GREEN);
    for (int i = 0; i < 2; i++) o.eye[i] = circle(r, CX - 11 + i * 22, CY - 5, 10, C_BG);
    o.lid = box(r, CX - 17, CY - 6, 34, 3, C_BG);
    for (int i = 0; i < MBARS; i++) o.mbar[i] = box(r, CX - 17 + i * 7, CY - 4, 4, 8, C_BG);
    for (int i = 0; i < SBARS; i++) o.sbar[i] = box(r, CX - 52 + i * 12, CY - 4, 7, 8, C_GREEN);

    o.num = text(r, CX - 60, CY - 30, 120, &hd_mono40b, C_GREEN, LV_TEXT_ALIGN_CENTER, LV_LABEL_LONG_CLIP);
    o.num_sub = text(r, CX - 40, CY + 14, 80, &hd_mono12, C_DIM, LV_TEXT_ALIGN_CENTER, LV_LABEL_LONG_CLIP);
        o.main = text(r, 8, 146, W - 16, &hd_mono20b, C_LIGHT, LV_TEXT_ALIGN_CENTER, LV_LABEL_LONG_DOT);
    o.sub = text(r, 8, 174, W - 16, &hd_mono16, C_DIM, LV_TEXT_ALIGN_CENTER, LV_LABEL_LONG_DOT);
    lv_obj_set_height(o.main, 24);
    o.bar_track = box(r, 12, 204, W - 24, 4, C_TRACK);
    o.bar_fill = box(r, 12, 204, 0, 4, C_GREEN);
    o.foot_l = text(r, 12, 216, 200, &hd_mono12, C_DIM, LV_TEXT_ALIGN_LEFT, LV_LABEL_LONG_DOT);
    o.foot_r = text(r, 200, 216, W - 212, &hd_mono12, C_DIM, LV_TEXT_ALIGN_RIGHT, LV_LABEL_LONG_CLIP);

    o.strip = box(r, 0, 210, W, 30, C_SEL);
    o.strip_dot = circle(r, 18, 225, 9, C_GREEN);
    o.strip_text = text(r, 30, 216, W - 40, &hd_mono12, C_LIGHT, LV_TEXT_ALIGN_LEFT, LV_LABEL_LONG_DOT);
    for (int i = 0; i < DOTS; i++) o.dot[i] = circle(r, CX, 12, 8, C_DIM);
    lv_timer_create(anim_cb, FRAME_MS, NULL);
}

void ui_orb_set_active(bool on) {
    o.active = on;
    show(o.root, on);
}

/* ---- раскладка ----------------------------------------------------------------------------- */
static void sub_lines(int n) { lv_obj_set_height(o.sub, n * 20); }   /* сколько строк текста под орбом */

static void hide_all(void) {
    for (int i = 0; i < HALOS; i++) show(o.halo[i], false);
    for (int i = 0; i < RINGS; i++) show(o.ring[i], false);
    for (int i = 0; i < MBARS; i++) show(o.mbar[i], false);
    for (int i = 0; i < SBARS; i++) show(o.sbar[i], false);
    for (int i = 0; i < DOTS; i++) show(o.dot[i], false);
    lv_obj_t *rest[] = {o.core, o.eye[0], o.eye[1], o.lid, o.arc, o.glow, o.num, o.num_sub, o.main, o.sub,
                        o.foot_l, o.foot_r, o.bar_track, o.bar_fill, o.strip, o.strip_dot, o.strip_text};
    for (size_t i = 0; i < sizeof rest / sizeof rest[0]; i++) show(rest[i], false);
    o.dots_n = 0;
    sub_lines(1);
}

static void say(lv_obj_t *l, const char *s, uint32_t c) {
    lv_label_set_text(l, s);
    ink(l, c);
    show(l, s[0] != 0);
}

static void core(uint32_t c, bool eyes) {
    o.color = c;
    fill(o.core, c);
    place(o.core, CX, CY, CORE);
    show(o.core, true);
    show(o.eye[0], eyes);
    show(o.eye[1], eyes);
}

static void dots(const hd_snapshot_t *s) {
    if (s->sess_n < 2) return;
    int n = s->sess_n, x0 = CX - (n - 1) * 8;
    o.dots_n = (uint8_t) n;
    for (int i = 0; i < n; i++) {
        const hd_sess_t *r = &s->sess[i];
        bool live = r->s == ST_WORKING || r->s == ST_LISTENING || r->s == ST_SPEAKING;
        o.dot_busy[i] = r->s == ST_WORKING && !r->sel;
        place(o.dot[i], x0 + i * 16, 12, r->sel ? 10 : 7);
        fill(o.dot[i], r->s == ST_STOPPED || r->s == ST_ERROR ? C_RED : live ? C_GREEN : C_DIM);
        opa(o.dot[i], r->sel ? 255 : 170);
        show(o.dot[i], true);
    }
}

/* Строка другой работающей сессии внизу. true - показана (нижний ряд занят). */
static bool strip(const hd_snapshot_t *s) {
    for (int i = 0; i < s->sess_n; i++) {
        const hd_sess_t *r = &s->sess[i];
        if (r->sel || r->s != ST_WORKING) continue;
        char buf[160];
        if (r->n) snprintf(buf, sizeof buf, "%s · %s · %u", r->t, r->a[0] ? r->a : hd_str()->strip_working, r->n);
        else snprintf(buf, sizeof buf, "%s · %s", r->t, r->a[0] ? r->a : hd_str()->strip_working);
        lv_label_set_text(o.strip_text, buf);
        show(o.strip, true);
        show(o.strip_dot, true);
        show(o.strip_text, true);
        return true;
    }
    return false;
}

void ui_orb_show(const hd_snapshot_t *s) {
    bool warn = s->has_ctx && s->ctx_pct >= WARN_PCT;
    uint32_t main_c = warn ? C_AMBER : C_GREEN;
    const hd_strings_t *L = hd_str();
    char buf[160];
    hide_all();
    o.link = true;
    o.st = s->state;
    dots(s);
    bool busy_other = strip(s);

    switch (s->state) {
    case ST_IDLE:
        for (int i = 0; i < HALOS; i++) {
            fill(o.halo[i], main_c);
            show(o.halo[i], true);
        }
        core(main_c, true);
        say(o.main, L->wake_orb, C_LIGHT);
        lv_obj_set_style_text_font(o.main, &hd_mono16, 0);
        say(o.sub, L->wake_orb_sub, C_DIM);
        lv_obj_set_style_text_font(o.sub, &hd_mono12, 0);
        if (!busy_other && s->last[0]) {
            snprintf(buf, sizeof buf, L->last, s->last);
            say(o.foot_l, buf, C_DIM);
            lv_obj_set_width(o.foot_l, W - 24);
            lv_obj_set_style_text_align(o.foot_l, LV_TEXT_ALIGN_CENTER, 0);
        }
        break;
    case ST_LISTENING:
        for (int i = 0; i < RINGS; i++) {
            lv_obj_set_style_border_color(o.ring[i], lv_color_hex(main_c), 0);
            show(o.ring[i], true);
        }
        core(main_c, false);
        for (int i = 0; i < MBARS; i++) show(o.mbar[i], true);
        say(o.main, L->listening, main_c);
        lv_obj_set_style_text_font(o.main, &hd_mono20b, 0);
        say(o.sub, s->text[0] ? s->text : L->listen_orb, s->text[0] ? C_LIGHT : C_DIM);
        sub_lines(busy_other ? 1 : 2);
        lv_obj_set_style_text_font(o.sub, &hd_mono16, 0);
        break;
    case ST_WORKING: {
        lv_obj_set_style_arc_color(o.arc, lv_color_hex(main_c), LV_PART_INDICATOR);
        show(o.arc, true);
        fill(o.glow, main_c);
        show(o.glow, true);
        snprintf(buf, sizeof buf, "%u", s->step);
        say(o.num, buf, main_c);
        lv_label_set_text(o.num_sub, hd_str()->step);
        show(o.num_sub, true);
        const hd_feed_t *f = s->feed_n ? &s->feed[s->feed_n - 1] : NULL;
        say(o.main, f ? f->tool : L->thinking, f && f->s == 'e' ? C_RED : C_LIGHT);
        lv_obj_set_style_text_font(o.main, &hd_mono20b, 0);
        say(o.sub, f ? f->text : "", C_DIM);
        lv_obj_set_style_text_font(o.sub, &hd_mono16, 0);
        lv_obj_set_width(o.bar_fill, s->has_ctx ? ((W - 24) * s->ctx_pct + 50) / 100 : 0);
        fill(o.bar_fill, main_c);
        show(o.bar_track, s->has_ctx);
        show(o.bar_fill, s->has_ctx);
        if (!busy_other) {
            say(o.foot_l, s->title[0] ? s->title : s->task, C_DIM);
            lv_obj_set_width(o.foot_l, 200);
            lv_obj_set_style_text_align(o.foot_l, LV_TEXT_ALIGN_LEFT, 0);
            snprintf(buf, sizeof buf, "%02u:%02u", (unsigned) (s->elapsed / 60), (unsigned) (s->elapsed % 60));
            say(o.foot_r, buf, C_DIM);
        }
        break;
    }
    case ST_SPEAKING:
        for (int i = 0; i < SBARS; i++) {
            fill(o.sbar[i], main_c);
            show(o.sbar[i], true);
        }
        say(o.main, L->speaking, main_c);
        lv_obj_set_style_text_font(o.main, &hd_mono20b, 0);
        say(o.sub, s->text, C_LIGHT);
        sub_lines(busy_other ? 1 : 2);
        lv_obj_set_style_text_font(o.sub, &hd_mono16, 0);
        if (!busy_other) {
            say(o.foot_l, L->stop_hint_orb, C_DIM);
            lv_obj_set_width(o.foot_l, W - 24);
            lv_obj_set_style_text_align(o.foot_l, LV_TEXT_ALIGN_CENTER, 0);
        }
        break;
    case ST_STOPPED:
    case ST_ERROR:
        core(C_RED, false);
        lv_obj_set_style_radius(o.core, 14, 0);
        say(o.main, s->state == ST_STOPPED ? L->interrupted : L->no_hermes, C_RED);
        lv_obj_set_style_text_font(o.main, &hd_mono20b, 0);
        say(o.sub, s->last, C_DIM);
        lv_obj_set_style_text_font(o.sub, &hd_mono16, 0);
        break;
    }
    if (s->state != ST_STOPPED && s->state != ST_ERROR) lv_obj_set_style_radius(o.core, LV_RADIUS_CIRCLE, 0);
}

void ui_orb_no_link(void) {
    hide_all();
    o.link = false;
    o.st = ST_ERROR;
    core(C_RED, false);
    lv_obj_set_style_radius(o.core, 14, 0);
    say(o.main, hd_str()->no_link, C_RED);
    lv_obj_set_style_text_font(o.main, &hd_mono20b, 0);
    say(o.sub, hd_str()->no_link_sub_orb, C_DIM);
    lv_obj_set_style_text_font(o.sub, &hd_mono16, 0);
}

/* ---- анимация ------------------------------------------------------------------------------ */
static void anim_cb(lv_timer_t *timer) {
    (void) timer;
    if (!o.active) return;
    uint32_t now = lv_tick_get();
    switch (o.st) {
    case ST_IDLE: {
        int b = tri(now, 3200, 1000);                               /* дыхание 3.2 с */
        place(o.core, CX, CY, CORE - 4 + b * 8 / 1000);
        for (int i = 0; i < HALOS; i++) place(o.halo[i], CX, CY, CORE + 16 + i * 16 + b * (6 + i * 3) / 1000);
        bool blink = now % 4200 < 140;                              /* моргание раз в 4 с */
        show(o.eye[0], !blink);
        show(o.eye[1], !blink);
        show(o.lid, blink);
        break;
    }
    case ST_LISTENING: {
        uint8_t level = audio_io_mic_level();
        if (now - o.last_push >= 80) {
            o.last_push = now;
            memmove(o.hist, o.hist + 1, MBARS - 1);
            o.hist[MBARS - 1] = level;
        }
        place(o.core, CX, CY, CORE - 8 + level * 24 / 100);
        for (int i = 0; i < MBARS; i++) {
            int h = 6 + o.hist[(i * 3) % MBARS] * 26 / 100;
            lv_obj_set_height(o.mbar[i], h);
            lv_obj_set_y(o.mbar[i], CY - h / 2);
        }
        for (int i = 0; i < RINGS; i++) {                           /* кольца расходятся, гаснут */
            int p = (int) ((now + (uint32_t) i * 600) % 1800);
            place(o.ring[i], CX, CY, CORE + p * 100 / 1800);
            lv_obj_set_style_border_opa(o.ring[i], (lv_opa_t) (200 - p * 200 / 1800), 0);
        }
        break;
    }
    case ST_WORKING: {
        lv_arc_set_rotation(o.arc, (int32_t) ((now * 36 / 100) % 360));   /* оборот в секунду */
        int g = tri(now, 1400, 1000);
        place(o.glow, CX, CY, CORE + g * 10 / 1000);
        opa(o.glow, 20 + g * 30 / 1000);
        break;
    }
    case ST_SPEAKING:
        for (int i = 0; i < SBARS; i++) {
            int h = 8 + (wave(now, i * 47, 3) * wave(now, i * 90 + 30, 7) / 1000) * 56 / 1000;
            lv_obj_set_height(o.sbar[i], h);
            lv_obj_set_y(o.sbar[i], CY - h / 2);
            opa(o.sbar[i], 110 + h * 145 / 64);
        }
        break;
    default:
        break;
    }
    for (int i = 0; i < o.dots_n; i++)
        if (o.dot_busy[i]) opa(o.dot[i], 80 + tri(now + (uint32_t) i * 300, 1200, 175));
    if (!lv_obj_has_flag(o.strip_dot, LV_OBJ_FLAG_HIDDEN)) opa(o.strip_dot, 80 + tri(now, 1200, 175));
}
