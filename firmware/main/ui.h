/* Экран Hermes Desk (LVGL 9), 320x240, вариант «Диспетчер»: макет sketches/002-screen-redesign/index.html. */
#pragma once
#include "lvgl.h"
#include "proto.h"

void ui_init(lv_obj_t *screen);                 /* создать все объекты и таймер анимации (40 мс) */
void ui_show(const hd_snapshot_t *s);           /* нарисовать снимок; вызывать под блокировкой LVGL */
void ui_show_no_link(void);                     /* "НЕТ СВЯЗИ С ПК": мост не отвечает 5 с */
