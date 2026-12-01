/* Hermes Desk: главный цикл.
 *
 * USB CDC -> строки -> hd_parse -> экран. Тач -> tap/hold/swipe -> CDC. 5 с без валидного снимка -> "НЕТ СВЯЗИ С ПК".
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
#include "tinyusb.h"
#include "tusb_cdc_acm.h"

#include "audio_io.h"
#include "input.h"
#include "proto.h"
#include "ui.h"
#include "usb_composite.h"

#define FW_VERSION "0.4.0"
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

static bool screen_touched(int *x) {
    lv_indev_t *indev = lv_indev_get_next(NULL);
    bool down = indev != NULL && lv_indev_get_state(indev) == LV_INDEV_STATE_PRESSED;
    *x = -1;
    if (down) {
        lv_point_t p;
        lv_indev_get_point(indev, &p);
        *x = p.x;
    }
    return down;
}

void app_main(void) {
    rx_stream = xStreamBufferCreate(8192, 1);      /* снимок до 3 КБ, запас на два подряд */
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

        int x;
        bool touched = screen_touched(&x);
        switch (input_feed_xy(touched, x, now_ms())) {
        case IN_TAP: cdc_send("{\"v\":1,\"ev\":\"tap\"}\n"); break;
        case IN_HOLD: cdc_send("{\"v\":1,\"ev\":\"hold\"}\n"); break;
        case IN_SWIPE_LEFT: cdc_send("{\"v\":1,\"ev\":\"swipe\",\"dir\":\"left\"}\n"); break;
        case IN_SWIPE_RIGHT: cdc_send("{\"v\":1,\"ev\":\"swipe\",\"dir\":\"right\"}\n"); break;
        default: break;
        }
        vTaskDelay(pdMS_TO_TICKS(20));
    }
}
