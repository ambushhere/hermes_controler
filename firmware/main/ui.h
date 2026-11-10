/* Экраны Hermes Desk (LVGL 9). Раскладка 320x240 повторяет bridge/hermes_desk/simulator.py:layout(). */
#pragma once
#include "lvgl.h"
#include "proto.h"

void ui_init(lv_obj_t *screen);                 /* создать все объекты один раз */
void ui_show(const hd_snapshot_t *s);           /* нарисовать снимок; вызывать под блокировкой LVGL */
void ui_show_no_link(void);                     /* "НЕТ СВЯЗИ С ПК": мост не отвечает 5 с */
