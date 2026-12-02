/* Разбор снимка экрана (protocol/PROTOCOL.md). Без зависимостей от железа и без malloc. */
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "hd_strings.h"

typedef enum { ST_IDLE, ST_LISTENING, ST_WORKING, ST_SPEAKING, ST_STOPPED, ST_ERROR } hd_state_t;
typedef enum { TH_ORB, TH_LIST } hd_theme_t;          /* тема экрана; нет поля или незнакомая - орб */

typedef struct {
    char s;            /* 'o' = ok, 'e' = err, 'r' = run */
    char tool[48];     /* действие: «Правлю файл» */
    char text[96];
} hd_feed_t;

#define HD_FEED_MAX 5

/* Строка списка сессий: название, состояние, действие, номер шага, выбрана ли (её подробности на экране). */
typedef struct {
    char t[64];
    hd_state_t s;
    char a[48];
    uint16_t n;
    bool sel;
} hd_sess_t;

#define HD_SESS_MAX 4

/* Карточка запроса агента (поле `ask`): подтверждение или уточнение. Размеры - с запасом на кириллицу
 * (2 байта на знак) и многоточие: мост режет text до 72 знаков, detail до 120, k до 8, t до 20. */
typedef enum { ASK_APPROVAL, ASK_CLARIFY } hd_ask_kind_t;

typedef struct {
    char k[36];        /* что вернуть в choose */
    char t[48];        /* надпись на кнопке */
} hd_choice_t;

#define HD_CHOICES_MAX 3

typedef struct {
    bool has;          /* поле ask было в снимке: карточка на экране */
    hd_ask_kind_t kind;
    char id[48];       /* id запроса; мост сверяет его в choose */
    char text[160];
    char detail[256];
    hd_choice_t choice[HD_CHOICES_MAX];
    uint8_t choice_n;
} hd_ask_t;

typedef struct {
    hd_state_t state;
    bool has_ctx;
    uint32_t ctx_used, ctx_max;
    uint8_t ctx_pct;
    char task[96];
    hd_feed_t feed[HD_FEED_MAX];
    uint8_t feed_n;
    uint16_t step;
    uint32_t elapsed;
    char text[768];
    char last[96];
    char title[96];
    hd_sess_t sess[HD_SESS_MAX];
    uint8_t sess_n;
    hd_theme_t theme;
    hd_lang_t lang;    /* язык надписей; нет поля или незнакомый - LANG_RU (мосты до 0.6.0) */
    hd_ask_t ask;
} hd_snapshot_t;

/* Разобрать одну строку JSON. false - строка битая или не версии 1; *out при этом не меняется. */
bool hd_parse(const char *line, size_t len, hd_snapshot_t *out);

/* Событие касания кнопки карточки: {"v":1,"ev":"choose","id":...,"choice":...}\n в buf.
 * Возвращает длину строки или 0, если не влезло (тогда ничего не отправлять). */
size_t hd_format_choose(char *buf, size_t cap, const char *id, const char *choice);

typedef struct {
    char buf[4096];
    size_t n;
    bool overflow;
} hd_linebuf_t;

/* Кормить байтами из порта. Когда пришёл '\n' и строка поместилась - вернуть её (с завершающим 0)
 * и длину; слишком длинная строка отбрасывается целиком. Указатель действителен до следующего вызова. */
const char *hd_linebuf_push(hd_linebuf_t *lb, uint8_t byte, size_t *len);
