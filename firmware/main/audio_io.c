#include "audio_io.h"

#include <string.h>

#include "audio_logic.h"
#include "bsp/esp-bsp.h"
#include "esp_codec_dev.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "tusb.h"
#include "usb_audio.h"

static const char *TAG = "audio_io";

#define MIC_GAIN_DB 30.0f
#define BLOCK_BYTES (AUDIO_BLOCK_SAMPLES * 2)

static esp_codec_dev_handle_t mic, spk;
static volatile uint8_t mic_level;          /* 0..100, обновляется каждые 10 мс */

uint8_t audio_io_mic_level(void) { return mic_level; }

/* Микрофон: читаем кодек всегда (он тактирует общую шину I2S), в USB отдаём, пока Windows слушает. */
static void mic_task(void *arg) {
    static int16_t block[AUDIO_BLOCK_SAMPLES];
    for (;;) {
        if (esp_codec_dev_read(mic, block, BLOCK_BYTES) != ESP_CODEC_DEV_OK) {
            vTaskDelay(pdMS_TO_TICKS(10));
            continue;
        }
        mic_level = audio_level_smooth(mic_level, audio_level(block, AUDIO_BLOCK_SAMPLES));
        if (usb_audio_mic_streaming() && tud_audio_mounted()) tud_audio_write(block, BLOCK_BYTES);
    }
}

/* Динамик: пишем в кодек блоками по 10 мс; запись блокируется по такту I2S и задаёт темп всему тракту.
 * Нет данных от Windows - тишина. Такты USB и I2S немного расходятся: audio_slip убирает или добавляет отсчёт. */
static void spk_task(void *arg) {
    static int16_t block[AUDIO_BLOCK_SAMPLES + 1];
    uint32_t seen_version = (uint32_t) -1;
    for (;;) {
        int16_t db;
        bool mute;
        uint32_t version;
        usb_audio_get_spk_control(&db, &mute, &version);
        if (version != seen_version) {
            seen_version = version;
            esp_codec_dev_set_out_vol(spk, audio_vol_percent(db, mute));
        }

        size_t samples = AUDIO_BLOCK_SAMPLES;
        if (usb_audio_spk_streaming() && tud_audio_mounted()) {
            uint32_t fill = tud_audio_available() / 2;
            uint16_t got = tud_audio_read(block, BLOCK_BYTES);
            if (got < BLOCK_BYTES) memset((uint8_t *) block + got, 0, BLOCK_BYTES - got);   /* недобор: тишина */
            else if (audio_slip(fill) > 0) block[samples++] = block[AUDIO_BLOCK_SAMPLES - 1];
            else if (audio_slip(fill) < 0) samples--;                                       /* последний отсчёт не пишем */
        } else {
            memset(block, 0, BLOCK_BYTES);
        }
        esp_codec_dev_write(spk, block, samples * 2);
    }
}

void audio_io_start(void) {
    spk = bsp_audio_codec_speaker_init();
    mic = bsp_audio_codec_microphone_init();
    if (!spk || !mic) {
        ESP_LOGE(TAG, "codec init failed (speaker %p, mic %p)", spk, mic);
        return;
    }
    esp_codec_dev_sample_info_t fs = {.sample_rate = AUDIO_RATE_HZ, .channel = 1, .bits_per_sample = 16};
    if (esp_codec_dev_open(spk, &fs) != ESP_CODEC_DEV_OK || esp_codec_dev_open(mic, &fs) != ESP_CODEC_DEV_OK) {
        ESP_LOGE(TAG, "codec open failed");
        return;
    }
    esp_codec_dev_set_in_gain(mic, MIC_GAIN_DB);
    esp_codec_dev_set_out_vol(spk, 0);                 /* до запроса Windows динамик молчит */
    xTaskCreate(mic_task, "audio_mic", 4096, NULL, 5, NULL);
    xTaskCreate(spk_task, "audio_spk", 4096, NULL, 5, NULL);
    ESP_LOGI(TAG, "audio started: %d Hz mono", AUDIO_RATE_HZ);
}
