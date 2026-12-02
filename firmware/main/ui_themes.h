/* Темы экрана. Каждая строит свои объекты в собственном контейнере 320x240 на экране;
 * ui.c показывает одну и переключает по полю `theme` снимка. Вызовы - под блокировкой LVGL. */
#pragma once
#include <stdbool.h>

#include "lvgl.h"
#include "proto.h"

void ui_list_init(lv_obj_t *parent);    /* «Диспетчер»: шаги и список сессий */
void ui_list_show(const hd_snapshot_t *s);
void ui_list_no_link(void);
void ui_list_set_active(bool on);

void ui_orb_init(lv_obj_t *parent);     /* «Орб»: крупный анимированный персонаж */
void ui_orb_show(const hd_snapshot_t *s);
void ui_orb_no_link(void);
void ui_orb_set_active(bool on);

/* Карточка запроса агента: поверх тем, пока в снимке есть `ask` (ui_ask.c). */
void ui_ask_init(lv_obj_t *parent);     /* создавать последней: её контейнер должен быть сверху */
void ui_ask_show(const hd_snapshot_t *s);
void ui_ask_set_active(bool on);
void ui_ask_pending(int idx);           /* подсветить нажатую кнопку (ответ отправлен) или -1 */
