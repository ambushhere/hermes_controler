/* Постоянные надписи прошивки на двух языках. Язык приходит в снимке (`lang`), без поля - русский
 * (так говорили мосты до 0.6.0). Последний язык прошивка помнит во флеше: экран «нет связи» после
 * включения рисуется до первого снимка. Строки моста (действия, кнопки, подсказки) переводит мост. */
#pragma once

typedef enum { LANG_RU, LANG_EN } hd_lang_t;

#define HD_LANG_N 2

typedef struct {
    const char *title[6];          /* шапка «Диспетчера» по hd_state_t */
    const char *sessions;          /* заголовок списка сессий */
    const char *untitled;          /* сессия без названия */
    const char *row_working;       /* строка сессии, которая работает, но действие неизвестно */
    const char *strip_working;     /* то же в полосе внизу орба */
    const char *step;              /* подпись под номером шага в орбе */
    const char *meta_step_ctx;     /* "%s · шаг %u · %u%%": время, шаг, процент контекста */
    const char *meta_step;         /* "%s · шаг %u" */
    const char *meta_ctx;          /* "контекст %u%% · %uk/%uk" */
    const char *meta_no_ctx;
    const char *thinking;
    const char *listen_list;       /* «Диспетчер»: пока речь не распознана */
    const char *listen_orb;
    const char *listening;         /* крупно в орбе */
    const char *speaking;
    const char *wake_hint;         /* «Диспетчер», одна строка */
    const char *wake_orb;          /* орб: две строки */
    const char *wake_orb_sub;
    const char *last;              /* "последнее: %s" */
    const char *brand;
    const char *interrupted;
    const char *no_hermes;
    const char *stop_hint_list;
    const char *stop_hint_orb;
    const char *no_link;
    const char *no_link_sub_orb;
    const char *no_link_sub_list;
    const char *ask_approval;      /* заголовок карточки */
    const char *ask_clarify;
} hd_strings_t;

extern const hd_strings_t HD_STRINGS[HD_LANG_N];

void hd_lang_set(hd_lang_t lang);
hd_lang_t hd_lang_get(void);
const hd_strings_t *hd_str(void);       /* надписи текущего языка */
