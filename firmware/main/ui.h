/* Экран Hermes Desk (LVGL 9), 320x240. Темы «Орб» и «Диспетчер» (sketches/002-screen-redesign), выбор - поле `theme` снимка;
 * карточка запроса агента (`ask`) поверх темы. */
#pragma once
#include "lvgl.h"
#include "proto.h"

void ui_init(lv_obj_t *screen);                 /* создать объекты обеих тем и их таймеры анимации */
void ui_show(const hd_snapshot_t *s);           /* нарисовать снимок; вызывать под блокировкой LVGL */
void ui_show_no_link(void);                     /* "НЕТ СВЯЗИ С ПК": мост не отвечает 5 с */
void ui_mark_choice(int idx);                   /* карточка: подсветить нажатую кнопку или -1 */
