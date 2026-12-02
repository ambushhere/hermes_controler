/* Экран Hermes Desk: выбор темы и карточка запроса. Тема приходит в снимке (`theme`), мост помнит выбор
 * пользователя. Пока в снимке есть `ask`, карточка закрывает тему (экран «нет связи» важнее карточки). */
#include "ui.h"

#include "ui_themes.h"

static hd_theme_t current = TH_ORB;
static bool asking;

static void apply(void) {
    ui_orb_set_active(!asking && current == TH_ORB);
    ui_list_set_active(!asking && current == TH_LIST);
    ui_ask_set_active(asking);
}

void ui_init(lv_obj_t *screen) {
    lv_obj_remove_flag(screen, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_set_style_bg_color(screen, lv_color_hex(0x07120d), 0);
    lv_obj_set_style_bg_opa(screen, LV_OPA_COVER, 0);
    ui_list_init(screen);
    ui_orb_init(screen);
    ui_ask_init(screen);
    apply();
}

void ui_show(const hd_snapshot_t *s) {
    hd_lang_set(s->lang);                 /* надписи ниже рисуются уже на языке снимка */
    bool ask = s->ask.has && s->state != ST_ERROR;
    if (s->theme != current || ask != asking) {
        current = s->theme;
        asking = ask;
        apply();
    }
    /* тема обновляется и под карточкой: когда карточка уйдёт, на экране сразу верное состояние */
    if (current == TH_ORB) ui_orb_show(s);
    else ui_list_show(s);
    if (asking) ui_ask_show(s);
}

void ui_show_no_link(void) {
    /* без связи карточку не показываем (ответ всё равно не дойдёт); тема остаётся последней выбранной */
    if (asking) {
        asking = false;
        apply();
    }
    if (current == TH_ORB) ui_orb_no_link();
    else ui_list_no_link();
}

void ui_mark_choice(int idx) { ui_ask_pending(idx); }
