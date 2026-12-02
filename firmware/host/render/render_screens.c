/* Рендер экранов прошивки на компьютере: настоящие ui_*.c + LVGL, без платы.
 * Для каждого образца протокола (protocol/samples/<name>.json) и каждой темы пишет кадр 320x240 в PPM.
 *     render_screens <выходная папка> <папка образцов> <имя> [<имя>...]
 * Запуск: firmware/host/render/render.sh (картинки для README - docs/img/screens/). */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "lvgl.h"
#include "../../main/proto.h"
#include "../../main/ui.h"

#define W 320
#define H 240
#define SETTLE_MS 1600      /* дать анимациям (спиннер, волна, появление строк) дойти до устойчивого вида */
#define STEP_MS 40

static uint32_t now;
static uint8_t mic;
static uint16_t fb[H * W];

uint8_t audio_io_mic_level(void) { return mic; }   /* заглушка audio_io.c: уровень микрофона для волны */
static uint32_t tick(void) { return now; }

static void flush(lv_display_t *d, const lv_area_t *a, uint8_t *px) {
    const uint16_t *src = (const uint16_t *) px;
    int w = lv_area_get_width(a);
    for (int y = a->y1; y <= a->y2; y++) memcpy(&fb[y * W + a->x1], &src[(y - a->y1) * w], w * 2);
    lv_display_flush_ready(d);
}

static void run(lv_display_t *d, int ms) {
    for (int t = 0; t < ms; t += STEP_MS) {
        now += STEP_MS;
        lv_timer_handler();
    }
    lv_refr_now(d);
}

static void save(const char *dir, const char *name) {
    char path[512];
    snprintf(path, sizeof path, "%s/%s.ppm", dir, name);
    FILE *f = fopen(path, "wb");
    if (!f) { perror(path); exit(1); }
    fprintf(f, "P6\n%d %d\n255\n", W, H);
    for (int i = 0; i < W * H; i++) {
        uint16_t c = fb[i];
        unsigned char rgb[3] = {(c >> 11) * 255 / 31, ((c >> 5) & 63) * 255 / 63, (c & 31) * 255 / 31};
        fwrite(rgb, 1, 3, f);
    }
    fclose(f);
    printf("%s\n", path);
}

static char *slurp(const char *path, size_t *len) {
    FILE *f = fopen(path, "rb");
    if (!f) { perror(path); exit(1); }
    static char buf[8192];
    *len = fread(buf, 1, sizeof buf - 1, f);
    buf[*len] = 0;
    fclose(f);
    return buf;
}

int main(int argc, char **argv) {
    if (argc < 4) { fprintf(stderr, "usage: %s OUTDIR SAMPLES NAME...\n", argv[0]); return 2; }
    lv_init();
    lv_tick_set_cb(tick);
    lv_display_t *d = lv_display_create(W, H);
    static uint8_t buf[W * H * 2];
    lv_display_set_buffers(d, buf, NULL, sizeof buf, LV_DISPLAY_RENDER_MODE_FULL);
    lv_display_set_flush_cb(d, flush);
    ui_init(lv_display_get_screen_active(d));

    static const struct { hd_theme_t th; const char *tag; } themes[] = {{TH_ORB, "orb"}, {TH_LIST, "list"}};
    for (int i = 3; i < argc; i++) {
        char path[512], name[256];
        snprintf(path, sizeof path, "%s/%s.json", argv[2], argv[i]);
        size_t len;
        char *text = slurp(path, &len);
        hd_snapshot_t s;
        if (!hd_parse(text, len, &s)) { fprintf(stderr, "%s: не разобрался\n", path); return 1; }
        mic = s.state == ST_LISTENING ? 70 : 0;
        for (size_t t = 0; t < sizeof themes / sizeof themes[0]; t++) {
            s.theme = themes[t].th;
            ui_show(&s);
            run(d, SETTLE_MS);
            snprintf(name, sizeof name, "%s-%s", argv[i], themes[t].tag);
            save(argv[1], name);
            if (s.ask.has) break;               /* карточка одинакова поверх любой темы */
        }
    }
    ui_show_no_link();
    run(d, SETTLE_MS);
    save(argv[1], "no_link-orb");
    return 0;
}
