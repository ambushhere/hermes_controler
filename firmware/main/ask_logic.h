/* Карточка запроса: геометрия кнопок и правило «одно касание - один ответ». Без LVGL и железа,
 * проверяется в firmware/host. Раскладка совпадает с эталоном bridge/hermes_desk/simulator.py. */
#pragma once
#include <stdbool.h>
#include <stdint.h>

#include "proto.h"

#define HD_ASK_W 320
#define HD_ASK_PAD 10
#define HD_ASK_BTN_Y 186
#define HD_ASK_BTN_H 46
#define HD_ASK_BTN_GAP 8
#define HD_ASK_HIT_SLOP 12          /* касание чуть выше кнопки тоже засчитывается: палец толще пикселя */
#define HD_ASK_RETRY_MS 4000        /* после ответа кнопки заперты, пока мост не уберёт карточку или не выйдет срок */

typedef struct {
    int x, y, w, h;
} hd_rect_t;

/* Кнопка i из n (n = 1..3): во всю ширину снизу, поровну. */
hd_rect_t hd_ask_button(int n, int i);

/* Какая кнопка под точкой касания: 0..n-1 или -1. Зазоры делятся пополам между соседями. */
int hd_ask_button_at(int n, int x, int y);

typedef struct {
    char id[48];                    /* карточка, на которую уже ответили */
    int idx;                        /* нажатая кнопка */
    uint32_t at;
} hd_ask_tap_t;

void hd_ask_tap_reset(hd_ask_tap_t *st);

/* Касание (x, y) по карточке a в момент now. Возвращает индекс кнопки, ответ которой надо
 * отправить, или -1 (мимо кнопок, нет кнопок, на эту карточку уже ответили и срок не вышел). */
int hd_ask_tap(hd_ask_tap_t *st, const hd_ask_t *a, int x, int y, uint32_t now_ms);

/* Нажатая и ещё ожидающая ответа кнопка этой карточки (для подсветки) или -1. */
int hd_ask_pending(const hd_ask_tap_t *st, const hd_ask_t *a, uint32_t now_ms);
