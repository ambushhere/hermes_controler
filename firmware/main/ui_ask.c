/* Карточка запроса агента поверх любой темы (protocol/PROTOCOL.md, «Карточка запроса»).
 * Эталон раскладки - bridge/hermes_desk/simulator.py::_ask_layout: заголовок и сессия сверху, команда или
 * вопрос кеглем 20 (до 3 строк), пояснение кеглем 16 (до 4 строк над кнопками), кнопки во всю ширину снизу. */
#include "ui_themes.h"

#include <string.h>

#include "ask_logic.h"

LV_FONT_DECLARE(hd_mono12);
LV_FONT_DECLARE(hd_mono14b);
LV_FONT_DECLARE(hd_mono16);
LV_FONT_DECLARE(hd_mono20b);

#define W HD_ASK_W
#define H 240
#define PAD HD_ASK_PAD
#define TEXT_Y 34
#define TEXT_LINES 3
#define DETAIL_LINES 4

#define C_BG 0x07120d
#define C_GREEN 0x5dffa0
#define C_DIM 0x3aa56a
#define C_LIGHT 0xd8ffe8
#define C_AMBER 0xffc45d
#define C_RED 0xff6b5d

static struct {
    lv_obj_t *root, *head, *sess, *text, *detail, *btn[HD_CHOICES_MAX], *label[HD_CHOICES_MAX];
    bool deny[HD_CHOICES_MAX];
    uint8_t n;
    int pending;
} k;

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

static lv_obj_t *text(lv_obj_t *parent, int x, int y, int w, const lv_font_t *font, uint32_t color,
                      lv_text_align_t align, lv_label_long_mode_t mode) {
    lv_obj_t *l = lv_label_create(parent);
    lv_obj_set_pos(l, x, y);
    lv_obj_set_width(l, w);
    lv_label_set_long_mode(l, mode);
    lv_obj_set_style_text_font(l, font, 0);
    lv_obj_set_style_text_color(l, lv_color_hex(color), 0);
    lv_obj_set_style_text_align(l, align, 0);
    lv_obj_set_height(l, lv_font_get_line_height(font));   /* одна строка; текст и пояснение - высоту задаёт show */
    lv_label_set_text(l, "");
    return l;
}

static void show(lv_obj_t *x, bool on) {
    if (on) lv_obj_remove_flag(x, LV_OBJ_FLAG_HIDDEN);
    else lv_obj_add_flag(x, LV_OBJ_FLAG_HIDDEN);
}

/* Текст меняется только если он другой: снимки идут несколько раз в секунду, лишняя перерисовка мигает. */
static bool set(lv_obj_t *l, const char *s) {
    if (strcmp(lv_label_get_text(l), s) == 0) return false;
    lv_label_set_text(l, s);
    return true;
}

static int glyphs(const char *s) {
    int n = 0;
    for (; *s; s++) n += ((unsigned char) *s & 0xC0) != 0x80;
    return n;
}

void ui_ask_init(lv_obj_t *parent) {
    memset(&k, 0, sizeof k);
    k.pending = -1;
    k.root = box(parent, 0, 0, W, H, C_BG);
    k.head = text(k.root, PAD, 8, 150, &hd_mono14b, C_AMBER, LV_TEXT_ALIGN_LEFT, LV_LABEL_LONG_CLIP);
    k.sess = text(k.root, 150, 9, W - 150 - PAD, &hd_mono12, C_DIM, LV_TEXT_ALIGN_RIGHT, LV_LABEL_LONG_DOT);
    k.text = text(k.root, PAD, TEXT_Y, W - 2 * PAD, &hd_mono20b, C_LIGHT, LV_TEXT_ALIGN_LEFT, LV_LABEL_LONG_DOT);
    k.detail = text(k.root, PAD, TEXT_Y, W - 2 * PAD, &hd_mono16, C_DIM, LV_TEXT_ALIGN_LEFT, LV_LABEL_LONG_DOT);
    for (int i = 0; i < HD_CHOICES_MAX; i++) {
        k.btn[i] = box(k.root, 0, HD_ASK_BTN_Y, 10, HD_ASK_BTN_H, C_GREEN);
        lv_obj_set_style_radius(k.btn[i], 6, 0);
        k.label[i] = text(k.btn[i], 4, 0, 10, &hd_mono16, C_BG, LV_TEXT_ALIGN_CENTER, LV_LABEL_LONG_DOT);
    }
    show(k.root, false);
}

void ui_ask_set_active(bool on) { show(k.root, on); }

static void paint_buttons(void) {
    for (int i = 0; i < k.n; i++) {
        uint32_t color = k.pending == i ? C_LIGHT : k.deny[i] ? C_RED : C_GREEN;
        lv_obj_set_style_bg_color(k.btn[i], lv_color_hex(color), 0);
        /* ответ отправлен: остальные кнопки гаснут, пока мост не уберёт карточку */
        lv_obj_set_style_bg_opa(k.btn[i], k.pending >= 0 && k.pending != i ? LV_OPA_30 : LV_OPA_COVER, 0);
    }
}

void ui_ask_pending(int idx) {
    if (idx == k.pending) return;
    k.pending = idx;
    paint_buttons();
}

static int line_h(const lv_font_t *font) { return lv_font_get_line_height(font); }

void ui_ask_show(const hd_snapshot_t *s) {
    const hd_ask_t *a = &s->ask;
    set(k.head, a->kind == ASK_CLARIFY ? hd_str()->ask_clarify : hd_str()->ask_approval);
    set(k.sess, s->title);

    bool changed = set(k.text, a->text) | set(k.detail, a->detail);
    if (changed || k.n != a->choice_n) {
        /* высота текста: сколько строк он занял, но не больше трёх (дальше многоточие) */
        int th = line_h(&hd_mono20b), dh = line_h(&hd_mono16);
        lv_obj_set_height(k.text, LV_SIZE_CONTENT);
        lv_obj_update_layout(k.text);
        int h = lv_obj_get_height(k.text);
        if (h > TEXT_LINES * th) h = TEXT_LINES * th;
        lv_obj_set_height(k.text, h);
        show(k.text, a->text[0] != 0);

        int y = TEXT_Y + (a->text[0] ? h : 0) + 6;
        int bottom = a->choice_n ? HD_ASK_BTN_Y - 6 : H - 6;
        int lines = (bottom - y) / dh;
        if (lines > DETAIL_LINES) lines = DETAIL_LINES;
        lv_obj_set_y(k.detail, y);
        if (lines > 0) {
            lv_obj_set_height(k.detail, LV_SIZE_CONTENT);
            lv_obj_update_layout(k.detail);
            int dh_need = lv_obj_get_height(k.detail);
            lv_obj_set_height(k.detail, dh_need < lines * dh ? dh_need : lines * dh);
        }
        show(k.detail, lines > 0 && a->detail[0] != 0);
    }

    k.n = a->choice_n;
    for (int i = 0; i < HD_CHOICES_MAX; i++) {
        bool on = i < k.n;
        show(k.btn[i], on);
        if (!on) continue;
        hd_rect_t r = hd_ask_button(k.n, i);
        lv_obj_set_pos(k.btn[i], r.x, r.y);
        lv_obj_set_size(k.btn[i], r.w, r.h);
        k.deny[i] = strcmp(a->choice[i].k, "deny") == 0;
        const lv_font_t *font = glyphs(a->choice[i].t) * 10 <= r.w - 8 ? &hd_mono16 : &hd_mono12;
        lv_obj_set_style_text_font(k.label[i], font, 0);
        lv_obj_set_width(k.label[i], r.w - 8);
        lv_obj_set_height(k.label[i], line_h(font));
        lv_obj_set_pos(k.label[i], 4, (r.h - line_h(font)) / 2);
        set(k.label[i], a->choice[i].t);
    }
    paint_buttons();
}
