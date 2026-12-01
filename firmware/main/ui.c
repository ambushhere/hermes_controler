/* Экран Hermes Desk: выбор темы. Тема приходит в снимке (`theme`), мост помнит выбор пользователя. */
#include "ui.h"

#include "ui_themes.h"

static hd_theme_t current = TH_ORB;

static void activate(hd_theme_t theme) {
    current = theme;
    ui_orb_set_active(theme == TH_ORB);
    ui_list_set_active(theme == TH_LIST);
}

void ui_init(lv_obj_t *screen) {
    lv_obj_remove_flag(screen, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_set_style_bg_color(screen, lv_color_hex(0x07120d), 0);
    lv_obj_set_style_bg_opa(screen, LV_OPA_COVER, 0);
    ui_list_init(screen);
    ui_orb_init(screen);
    activate(current);
}

void ui_show(const hd_snapshot_t *s) {
    if (s->theme != current) activate(s->theme);
    if (current == TH_ORB) ui_orb_show(s);
    else ui_list_show(s);
}

void ui_show_no_link(void) {
    /* без связи тема остаётся последней выбранной */
    if (current == TH_ORB) ui_orb_no_link();
    else ui_list_no_link();
}
