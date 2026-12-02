/* Hermes Desk: главный цикл.
 *
 * USB CDC -> строки -> hd_parse -> экран. Тач -> tap/hold/swipe -> CDC. 5 с без валидного снимка -> "НЕТ СВЯЗИ С ПК".
 * Пока на экране карточка запроса (`ask`), касание кнопки -> choose, мимо кнопок - ничего, свайп не листает темы.
 * Звук (USB Audio) добавляется отдельным этапом: см. firmware/README.md.
 */
#include <stdio.h>
#include <string.h>

#include "bsp/esp-bsp.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/stream_buffer.h"
#include "freertos/task.h"
#include "nvs.h"
#include "nvs_flash.h"
#include "tinyusb.h"
#include "tusb_cdc_acm.h"

#include "ask_logic.h"
#include "audio_io.h"
#include "input.h"
#include "proto.h"
#include "ui.h"
#include "usb_composite.h"

#define FW_VERSION "0.6.0"
#define LINK_TIMEOUT_MS 5000
#define BACKLIGHT_PCT 60

static const char *TAG = "hermes_desk";

static StreamBufferHandle_t rx_stream;
static volatile bool cdc_opened;

static uint32_t now_ms(void) { return (uint32_t) (esp_timer_get_time() / 1000); }

static void cdc_send(const char *line) {
    if (!cdc_opened) return;
    size_t n = strlen(line);
    tinyusb_cdcacm_write_queue(TINYUSB_CDC_ACM_0, (const uint8_t *) line, n);
    tinyusb_cdcacm_write_flush(TINYUSB_CDC_ACM_0, 0);
}

/* Язык надписей во флеше: экран «нет связи» после включения рисуется на последнем языке моста. */
static hd_lang_t lang_load(void) {
    esp_err_t err = nvs_flash_init();
    if (err == ESP_ERR_NVS_NO_FREE_PAGES || err == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        nvs_flash_erase();
        err = nvs_flash_init();
    }
    uint8_t v = LANG_EN;                              /* ничего не сохранено: английский */
    nvs_handle_t h;
    if (err == ESP_OK && nvs_open("hdesk", NVS_READONLY, &h) == ESP_OK) {
        nvs_get_u8(h, "lang", &v);
        nvs_close(h);
    }
    return v < HD_LANG_N ? (hd_lang_t) v : LANG_EN;
}

static void lang_save(hd_lang_t lang) {
    nvs_handle_t h;
    if (nvs_open("hdesk", NVS_READWRITE, &h) != ESP_OK) return;
    if (nvs_set_u8(h, "lang", (uint8_t) lang) == ESP_OK) nvs_commit(h);
    nvs_close(h);
}

static void send_hello(void) { cdc_send("{\"v\":1,\"ev\":\"hello\",\"fw\":\"" FW_VERSION "\"}\n"); }

static void on_rx(int itf, cdcacm_event_t *event) {
    uint8_t buf[64];
    size_t got = 0;
    if (tinyusb_cdcacm_read((tinyusb_cdcacm_itf_t) itf, buf, sizeof buf, &got) == ESP_OK && got > 0) {
        xStreamBufferSend(rx_stream, buf, got, 0);      /* при переполнении байты теряются: следующий снимок исправит */
    }
}

static void on_line_state(int itf, cdcacm_event_t *event) {
    cdc_opened = event->line_state_changed_data.dtr;
    if (cdc_opened) send_hello();
}

static void usb_start(void) {
    const tinyusb_config_t tusb_cfg = {
        .device_descriptor = &hd_device_desc,
        .string_descriptor = hd_string_desc,
        .string_descriptor_count = hd_string_desc_count,
        .configuration_descriptor = hd_config_desc,
    };
    ESP_ERROR_CHECK(tinyusb_driver_install(&tusb_cfg));
    const tinyusb_config_cdcacm_t acm = {
        .usb_dev = TINYUSB_USBDEV_0,
        .cdc_port = TINYUSB_CDC_ACM_0,
        .rx_unread_buf_sz = 512,
        .callback_rx = on_rx,
        .callback_rx_wanted_char = NULL,
        .callback_line_state_changed = on_line_state,
        .callback_line_coding_changed = NULL,
    };
    ESP_ERROR_CHECK(tusb_cdc_acm_init(&acm));
}

static bool screen_touched(int *x, int *y) {
    lv_indev_t *indev = lv_indev_get_next(NULL);
    bool down = indev != NULL && lv_indev_get_state(indev) == LV_INDEV_STATE_PRESSED;
    *x = *y = -1;
    if (down) {
        lv_point_t p;
        lv_indev_get_point(indev, &p);
        *x = p.x;
        *y = p.y;
    }
    return down;
}

/* Касание карточки: ответ кнопкой под пальцем (одна отправка на карточку, см. ask_logic.h). */
static void choose(hd_ask_tap_t *taps, const hd_ask_t *ask, uint32_t now) {
    int x, y;
    if (!input_press_point(&x, &y)) return;
    int i = hd_ask_tap(taps, ask, x, y, now);
    if (i < 0) return;
    char line[160];
    if (hd_format_choose(line, sizeof line, ask->id, ask->choice[i].k)) cdc_send(line);
    ESP_LOGI(TAG, "choose %s -> %s", ask->id, ask->choice[i].k);
}

void app_main(void) {
    rx_stream = xStreamBufferCreate(8192, 1);      /* снимок до 3 КБ, запас на два подряд */
    hd_lang_t saved_lang = lang_load();
    hd_lang_set(saved_lang);
    lv_display_t *disp = bsp_display_start();
    bsp_display_brightness_set(BACKLIGHT_PCT);
    bsp_display_lock(0);
    ui_init(lv_display_get_screen_active(disp));
    ui_show_no_link();
    bsp_display_unlock();
    usb_start();
    audio_io_start();
    ESP_LOGI(TAG, "Hermes Desk %s started", FW_VERSION);

    static hd_linebuf_t lb;
    static hd_snapshot_t snap;
    uint32_t last_ok = now_ms();
    bool no_link_shown = true;
    static hd_ask_tap_t taps;
    int marked = -1;
    hd_ask_tap_reset(&taps);
    input_reset();

    for (;;) {
        uint8_t chunk[64];
        size_t n;
        bool updated = false;
        while ((n = xStreamBufferReceive(rx_stream, chunk, sizeof chunk, 0)) > 0) {
            for (size_t i = 0; i < n; i++) {
                size_t len;
                const char *line = hd_linebuf_push(&lb, chunk[i], &len);
                if (line != NULL && hd_parse(line, len, &snap)) {
                    updated = true;
                    last_ok = now_ms();
                }
            }
        }
        if (updated && snap.lang != saved_lang) {          /* пишем только при смене языка: флеш не изнашивается */
            saved_lang = snap.lang;
            lang_save(saved_lang);
            ESP_LOGI(TAG, "language -> %s", saved_lang == LANG_EN ? "en" : "ru");
        }
        if (updated) {
            bsp_display_lock(0);
            ui_show(&snap);
            bsp_display_unlock();
            no_link_shown = false;
        } else if (!no_link_shown && now_ms() - last_ok >= LINK_TIMEOUT_MS) {
            bsp_display_lock(0);
            ui_show_no_link();
            bsp_display_unlock();
            no_link_shown = true;
        }

        int x, y;
        uint32_t now = now_ms();
        bool card = !no_link_shown && snap.ask.has && snap.state != ST_ERROR;
        bool touched = screen_touched(&x, &y);
        switch (input_feed_pt(touched, x, y, now)) {
        case IN_TAP:
            if (card) choose(&taps, &snap.ask, now);
            else cdc_send("{\"v\":1,\"ev\":\"tap\"}\n");
            break;
        case IN_HOLD: cdc_send("{\"v\":1,\"ev\":\"hold\"}\n"); break;
        case IN_SWIPE_LEFT: if (!card) cdc_send("{\"v\":1,\"ev\":\"swipe\",\"dir\":\"left\"}\n"); break;
        case IN_SWIPE_RIGHT: if (!card) cdc_send("{\"v\":1,\"ev\":\"swipe\",\"dir\":\"right\"}\n"); break;
        default: break;
        }
        int pending = card ? hd_ask_pending(&taps, &snap.ask, now) : -1;
        if (pending != marked) {                       /* подсветка нажатой кнопки, пока мост не ответил */
            bsp_display_lock(0);
            ui_mark_choice(pending);
            bsp_display_unlock();
            marked = pending;
        }
        vTaskDelay(pdMS_TO_TICKS(20));
    }
}
