/* Тесты логики прошивки на обычном компьютере: разбор протокола, буфер строк, жесты.
 * Сборка и запуск: firmware/host/run_tests.sh (gcc, без ESP-IDF). */
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "../main/audio_logic.h"
#include "../main/input.h"
#include "../main/proto.h"

static int checks;
#define CHECK(cond) do { checks++; if (!(cond)) { printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond); exit(1); } } while (0)

static char *slurp(const char *name, size_t *len) {
    char path[512];
    snprintf(path, sizeof path, "../../protocol/samples/%s.json", name);
    FILE *f = fopen(path, "rb");
    if (!f) { printf("cannot open %s\n", path); exit(1); }
    static char buf[8192];
    *len = fread(buf, 1, sizeof buf - 1, f);
    buf[*len] = 0;
    fclose(f);
    return buf;
}

static hd_snapshot_t parse_sample(const char *name) {
    size_t len;
    char *text = slurp(name, &len);
    hd_snapshot_t s;
    memset(&s, 0xAA, sizeof s);
    CHECK(hd_parse(text, len, &s));
    return s;
}

static bool parse(const char *json, hd_snapshot_t *s) { return hd_parse(json, strlen(json), s); }

static void test_samples(void) {
    hd_snapshot_t s = parse_sample("idle");
    CHECK(s.state == ST_IDLE && s.has_ctx && s.ctx_pct == 42 && s.ctx_used == 84000 && s.ctx_max == 200000);
    CHECK(s.feed_n == 0 && s.step == 0 && strcmp(s.last, "тесты прошли") == 0);

    s = parse_sample("working");
    CHECK(s.state == ST_WORKING && s.ctx_pct == 57 && s.feed_n == 4 && s.step == 4 && s.elapsed == 72);
    CHECK(s.feed[3].s == 'r' && strcmp(s.feed[3].tool, "Команда") == 0);
    CHECK(strcmp(s.title, "Почему падает деплой") == 0 && s.sess_n == 1 && s.sess[0].sel && s.sess[0].s == ST_WORKING);
    CHECK(strcmp(s.feed[3].text, "docker compose logs api") == 0);
    CHECK(s.feed[0].s == 'o' && strcmp(s.feed[2].text, "\"healthcheck\"") == 0);
    CHECK(strcmp(s.task, "найди, почему падает деплой") == 0);

    s = parse_sample("listening");
    CHECK(s.state == ST_LISTENING && strstr(s.text, "почини") != NULL);
    s = parse_sample("speaking");
    CHECK(s.state == ST_SPEAKING && s.step == 7 && strstr(s.text, "8080") != NULL && strstr(s.text, "—") != NULL);
    s = parse_sample("ctx_warn");
    CHECK(s.state == ST_WORKING && s.ctx_pct == 88 && s.feed_n == 2);
    s = parse_sample("stopped");
    CHECK(s.state == ST_STOPPED && strstr(s.last, "Команда") != NULL);
    s = parse_sample("multi");
    CHECK(s.sess_n == 3 && s.sess[0].sel && !s.sess[1].sel && s.sess[1].s == ST_IDLE && s.sess[1].a[0] == 0);
    CHECK(s.sess[2].s == ST_WORKING && s.sess[2].n == 3 && strcmp(s.sess[2].a, "Ищу в сети") == 0);
    CHECK(strcmp(s.sess[2].t, "Обзор Hetzner") == 0);
    s = parse_sample("error");
    CHECK(s.state == ST_ERROR && !s.has_ctx);
}

static void test_minimal_and_null_ctx(void) {
    hd_snapshot_t s;
    CHECK(parse("{\"v\":1,\"state\":\"idle\",\"ctx\":null}", &s));
    CHECK(s.state == ST_IDLE && !s.has_ctx && s.feed_n == 0 && s.task[0] == 0 && s.text[0] == 0);
    CHECK(parse("  {\"state\":\"working\",\"unknown\":{\"a\":[1,{\"b\":null}],\"c\":\"x\"},\"v\":1,\"step\":3}\r", &s));
    CHECK(s.state == ST_WORKING && s.step == 3);
}

static void test_rejects_bad_input(void) {
    hd_snapshot_t s, before;
    CHECK(parse("{\"v\":1,\"state\":\"working\",\"step\":9,\"task\":\"keep\"}", &s));
    before = s;
    const char *bad[] = {
        "{\"v\":2,\"state\":\"idle\"}", "{oops", "", "[]", "null", "{\"v\":1}", "{\"v\":1,\"state\":\"dancing\"}",
        "{\"v\":1,\"state\":\"idle\",\"feed\":[{\"s\":\"ok\",\"tool\":", "{\"v\":1,\"state\":\"idle\"} trailing",
        "{\"v\":1,\"state\":\"idle\",\"task\":\"unterminated}", "{\"v\":\"1\",\"state\":\"idle\"}",
        "{\"v\":1,\"state\":\"idle\",\"ctx\":{\"used\":1,\"max\":2,\"pct\":\"x\"}}",
        "{\"v\":1,\"state\":\"idle\",\"feed\":{}}",
    };
    for (size_t i = 0; i < sizeof bad / sizeof bad[0]; i++) {
        CHECK(!parse(bad[i], &s));
        CHECK(memcmp(&s, &before, sizeof s) == 0);
    }
    /* глубокая вложенность не роняет разбор */
    char deep[600];
    size_t n = (size_t) snprintf(deep, sizeof deep, "{\"v\":1,\"state\":\"idle\",\"x\":");
    for (int i = 0; i < 200; i++) deep[n++] = '[';
    deep[n] = 0;
    CHECK(!parse(deep, &s));
}

static void test_audio_level(void) {
    int16_t z[160] = {0}, loud[160], mid[160];
    for (int i = 0; i < 160; i++) {
        loud[i] = (int16_t) (i % 2 ? -30000 : 30000);
        mid[i] = (int16_t) (i % 2 ? -1000 : 1000);
    }
    CHECK(audio_level(z, 160) == 0);
    CHECK(audio_level(loud, 160) == 100);
    uint8_t m = audio_level(mid, 160);
    CHECK(m > 20 && m < 70);                                  /* -30 дБ - середина шкалы */
    int16_t neg[1] = {-32768};
    CHECK(audio_level(neg, 1) == 100);                        /* -32768 не переполняет модуль */
    CHECK(audio_level_smooth(10, 80) == 80);                  /* вверх сразу */
    CHECK(audio_level_smooth(80, 0) == 60 && audio_level_smooth(1, 0) == 0);   /* вниз плавно, до нуля */
}

static void test_sessions(void) {
    hd_snapshot_t s;
    /* шесть строк -> четыре; незнакомое состояние строки = idle; лишние поля пропускаются */
    CHECK(parse("{\"v\":1,\"state\":\"idle\",\"sess\":[{\"t\":\"a\",\"s\":\"dancing\",\"x\":[1]},{\"t\":\"b\"},"
                "{\"t\":\"c\"},{\"t\":\"d\",\"sel\":true,\"n\":-4},{\"t\":\"e\"},{\"t\":\"f\"}]}", &s));
    CHECK(s.sess_n == 4 && s.sess[0].s == ST_IDLE && s.sess[3].sel && s.sess[3].n == 0 && strcmp(s.sess[3].t, "d") == 0);
    /* старый снимок без sess и title - пустой список */
    CHECK(parse("{\"v\":1,\"state\":\"idle\"}", &s));
    CHECK(s.sess_n == 0 && s.title[0] == 0 && s.theme == TH_ORB);
    CHECK(parse("{\"v\":1,\"state\":\"idle\",\"theme\":\"list\"}", &s) && s.theme == TH_LIST);
    CHECK(parse("{\"v\":1,\"state\":\"idle\",\"theme\":\"neon-pink\"}", &s) && s.theme == TH_ORB);
    CHECK(!parse("{\"v\":1,\"state\":\"idle\",\"sess\":[{\"sel\":1}]}", &s));
    CHECK(!parse("{\"v\":1,\"state\":\"idle\",\"sess\":{}}", &s));
}

static void test_limits(void) {
    hd_snapshot_t s;
    /* 9 записей ленты -> остаются последние пять */
    char json[4096] = "{\"v\":1,\"state\":\"working\",\"feed\":[";
    for (int i = 0; i < 9; i++) {
        char item[80];
        snprintf(item, sizeof item, "%s{\"s\":\"%s\",\"tool\":\"t%d\",\"text\":\"x\"}", i ? "," : "",
                 i == 8 ? "run" : (i == 7 ? "err" : "ok"), i);
        strcat(json, item);
    }
    strcat(json, "]}");
    CHECK(parse(json, &s));
    CHECK(s.feed_n == 5 && strcmp(s.feed[0].tool, "t4") == 0 && strcmp(s.feed[4].tool, "t8") == 0);
    CHECK(s.feed[4].s == 'r' && s.feed[3].s == 'e' && s.feed[2].s == 'o');

    /* слишком длинный текст обрезается по границе символа UTF-8 */
    static char big[6000];
    strcpy(big, "{\"v\":1,\"state\":\"speaking\",\"text\":\"");
    for (int i = 0; i < 1000; i++) strcat(big, "я");
    strcat(big, "\"}");
    CHECK(parse(big, &s));
    size_t len = strlen(s.text);
    CHECK(len <= sizeof s.text - 1 && len >= sizeof s.text - 3 && len % 2 == 0);
    CHECK((unsigned char) s.text[len - 2] == 0xD1 && (unsigned char) s.text[len - 1] == 0x8F);

    /* pct вне диапазона прижимается, отрицательные числа -> 0 */
    CHECK(parse("{\"v\":1,\"state\":\"idle\",\"ctx\":{\"used\":5,\"max\":4,\"pct\":250},\"step\":-3}", &s));
    CHECK(s.has_ctx && s.ctx_pct == 100 && s.step == 0);
    /* экранирование */
    CHECK(parse("{\"v\":1,\"state\":\"idle\",\"last\":\"a\\\"b\\\\c\\n\\u044f\\u00ab\"}", &s));
    CHECK(strcmp(s.last, "a\"b\\c я«") == 0);
}

static const char *feed_str(hd_linebuf_t *lb, const char *bytes, size_t n, size_t *len, int *lines) {
    const char *last = NULL;
    for (size_t i = 0; i < n; i++) {
        size_t l;
        const char *line = hd_linebuf_push(lb, (uint8_t) bytes[i], &l);
        if (line) { last = line; *len = l; (*lines)++; }
    }
    return last;
}

static void test_linebuf(void) {
    static hd_linebuf_t lb;
    memset(&lb, 0, sizeof lb);
    size_t len = 0;
    int lines = 0;
    const char *line = feed_str(&lb, "{\"v\":1}\n", 8, &len, &lines);
    CHECK(line && lines == 1 && len == 7 && strcmp(line, "{\"v\":1}") == 0);

    /* 5000 байт без конца строки, затем нормальная строка: первая отброшена, вторая цела */
    static char junk[5000];
    memset(junk, 'x', sizeof junk);
    lines = 0;
    CHECK(feed_str(&lb, junk, sizeof junk, &len, &lines) == NULL && lines == 0);
    CHECK(feed_str(&lb, "\n", 1, &len, &lines) == NULL && lines == 0);
    const char *ok = "{\"v\":1,\"state\":\"idle\"}\n";
    line = feed_str(&lb, ok, strlen(ok), &len, &lines);
    hd_snapshot_t s;
    CHECK(line && lines == 1 && hd_parse(line, len, &s) && s.state == ST_IDLE);

    /* пустые строки и \r\n */
    lines = 0;
    line = feed_str(&lb, "\n\r\nab\r\n", 7, &len, &lines);
    CHECK(line && strcmp(line, "ab") == 0 && len == 2);
}

static void test_input(void) {
    input_reset();
    CHECK(input_feed(true, 0) == IN_NONE);
    CHECK(input_feed(true, 100) == IN_NONE);
    CHECK(input_feed(false, 200) == IN_NONE);                /* отпускание подтверждается только через 120 мс */
    CHECK(input_feed(false, 319) == IN_NONE);
    CHECK(input_feed(false, 320) == IN_TAP);                 /* касание 200 мс -> один tap */
    CHECK(input_feed(false, 400) == IN_NONE);

    input_reset();
    CHECK(input_feed(true, 1000) == IN_NONE);
    CHECK(input_feed(true, 1799) == IN_NONE);
    CHECK(input_feed(true, 1800) == IN_HOLD);                /* удержание 800 мс -> hold один раз */
    CHECK(input_feed(true, 2500) == IN_NONE);
    CHECK(input_feed(false, 2600) == IN_NONE);
    CHECK(input_feed(false, 2800) == IN_NONE);               /* после hold отпускание - не tap */

    input_reset();
    CHECK(input_feed(true, 0) == IN_NONE);
    CHECK(input_feed(false, 20) == IN_NONE);                 /* дребезг короче 30 мс */
    CHECK(input_feed(false, 150) == IN_NONE);

    input_reset();                                           /* два отдельных касания -> два tap */
    CHECK(input_feed(true, 0) == IN_NONE && input_feed(false, 100) == IN_NONE);
    CHECK(input_feed(false, 230) == IN_TAP);
    CHECK(input_feed(true, 300) == IN_NONE && input_feed(false, 400) == IN_NONE);
    CHECK(input_feed(false, 530) == IN_TAP);

    input_reset();                                           /* тач-контроллер мигает: одно касание = один tap */
    {
        const bool pattern[] = {1, 1, 0, 1, 1, 0, 0, 1, 0, 1, 1, 1};   /* шаг 20 мс, разрывы короче 120 мс */
        int taps = 0;
        for (unsigned i = 0; i < sizeof pattern; i++) taps += input_feed(pattern[i], i * 20) == IN_TAP;
        for (unsigned i = 0; i < 12; i++) taps += input_feed(false, 240 + i * 20) == IN_TAP;
        CHECK(taps == 1);
    }

    input_reset();                                           /* разрыв посреди удержания не сбрасывает таймер hold */
    CHECK(input_feed(true, 0) == IN_NONE);
    CHECK(input_feed(false, 300) == IN_NONE);
    CHECK(input_feed(true, 340) == IN_NONE);
    CHECK(input_feed(true, 800) == IN_HOLD);

    input_reset();                                           /* переполнение счётчика миллисекунд */
    CHECK(input_feed(true, 0xFFFFFF00u) == IN_NONE);
    CHECK(input_feed(true, 0x00000300u) == IN_HOLD);
}

static void test_swipe(void) {
    input_reset();                                           /* ведём палец влево на 120 px за 300 мс */
    CHECK(input_feed_xy(true, 250, 0) == IN_NONE);
    CHECK(input_feed_xy(true, 200, 100) == IN_NONE);
    CHECK(input_feed_xy(true, 130, 300) == IN_NONE);
    CHECK(input_feed_xy(false, -1, 320) == IN_NONE);
    CHECK(input_feed_xy(false, -1, 450) == IN_SWIPE_LEFT);

    input_reset();                                           /* медленный свайп вправо: hold не срабатывает */
    CHECK(input_feed_xy(true, 50, 0) == IN_NONE);
    CHECK(input_feed_xy(true, 140, 500) == IN_NONE);
    CHECK(input_feed_xy(true, 200, 900) == IN_NONE);
    CHECK(input_feed_xy(false, -1, 1000) == IN_NONE);
    CHECK(input_feed_xy(false, -1, 1200) == IN_SWIPE_RIGHT);

    input_reset();                                           /* дрожь пальца меньше порога - обычный tap */
    CHECK(input_feed_xy(true, 160, 0) == IN_NONE);
    CHECK(input_feed_xy(true, 190, 100) == IN_NONE);
    CHECK(input_feed_xy(false, -1, 200) == IN_NONE);
    CHECK(input_feed_xy(false, -1, 330) == IN_TAP);

    input_reset();                                           /* после hold сдвиг уже ничего не значит */
    CHECK(input_feed_xy(true, 100, 0) == IN_NONE);
    CHECK(input_feed_xy(true, 100, 800) == IN_HOLD);
    CHECK(input_feed_xy(true, 250, 900) == IN_NONE);
    CHECK(input_feed_xy(false, -1, 1000) == IN_NONE && input_feed_xy(false, -1, 1200) == IN_NONE);
}

static void test_audio_slip(void) {
    /* fill - сколько отсчётов динамика лежит в USB-буфере; цель около 40 мс = 640 отсчётов при 16 кГц */
    CHECK(audio_slip(640) == 0);
    CHECK(audio_slip(AUDIO_FILL_LOW) == 0);                  /* границы зоны покоя включены */
    CHECK(audio_slip(AUDIO_FILL_HIGH) == 0);
    CHECK(audio_slip(AUDIO_FILL_LOW - 1) == +1);             /* буфер пустеет: повторить отсчёт */
    CHECK(audio_slip(0) == +1);
    CHECK(audio_slip(AUDIO_FILL_HIGH + 1) == -1);            /* буфер копится: выбросить отсчёт */
    CHECK(audio_slip(100000) == -1);
    CHECK(AUDIO_FILL_LOW == 320 && AUDIO_FILL_HIGH == 960);  /* 20 мс и 60 мс */
}

static void test_audio_vol_percent(void) {
    /* Windows шлёт громкость в 1/256 дБ; диапазон, который мы объявляем, от -50 дБ до 0 дБ */
    CHECK(audio_vol_percent(0, false) == 100);
    CHECK(audio_vol_percent(-50 * 256, false) == 0);
    CHECK(audio_vol_percent(-25 * 256, false) == 50);
    CHECK(audio_vol_percent(-12 * 256, false) == 76);        /* 100 * 38 / 50 = 76 */
    CHECK(audio_vol_percent(-32768, false) == 0);            /* минус бесконечность (0x8000) */
    CHECK(audio_vol_percent(5 * 256, false) == 100);         /* выше нуля не уходим */
    CHECK(audio_vol_percent(0, true) == 0);                  /* mute важнее громкости */
    CHECK(audio_vol_percent(-50 * 256, true) == 0);
}

int main(void) {
    test_audio_slip();
    test_audio_vol_percent();
    test_samples();
    test_minimal_and_null_ctx();
    test_rejects_bad_input();
    test_audio_level();
    test_sessions();
    test_limits();
    test_linebuf();
    test_input();
    test_swipe();
    printf("ALL PASSED (%d checks)\n", checks);
    return 0;
}
