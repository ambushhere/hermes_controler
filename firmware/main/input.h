/* Касание экрана -> жесты. Чистая логика: время и состояние тача передаются снаружи. */
#pragma once
#include <stdbool.h>
#include <stdint.h>

#define HD_HOLD_MS 800
#define HD_DEBOUNCE_MS 30        /* касание короче - помеха */
#define HD_RELEASE_MS 120        /* разрыв короче - тач мигнул, палец не убран */
#define HD_SWIPE_PX 70           /* сдвиг пальца по горизонтали - свайп, а не tap и не hold */

typedef enum { IN_NONE, IN_TAP, IN_HOLD, IN_SWIPE_LEFT, IN_SWIPE_RIGHT } hd_input_t;

hd_input_t input_feed(bool touched, uint32_t now_ms);            /* без координат: только tap и hold */
hd_input_t input_feed_xy(bool touched, int x, uint32_t now_ms);  /* x < 0 - координата неизвестна */
hd_input_t input_feed_pt(bool touched, int x, int y, uint32_t now_ms);
/* Где палец коснулся экрана в последнем касании (для кнопок карточки). false - точка неизвестна. */
bool input_press_point(int *x, int *y);
void input_reset(void);
