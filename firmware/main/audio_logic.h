/* Звук: чистая логика без железа (проверяется на компьютере). */
#pragma once
#include <stdbool.h>
#include <stdint.h>

#define AUDIO_RATE_HZ 16000                      /* и микрофон, и динамик: моно, 16 бит */
#define AUDIO_BLOCK_SAMPLES 160                  /* 10 мс */
#define AUDIO_FILL_LOW 320                       /* 20 мс: меньше - буфер динамика пустеет */
#define AUDIO_FILL_HIGH 960                      /* 60 мс: больше - буфер копится */

/* Расхождение тактов USB и I2S: -1 = выбросить один отсчёт, +1 = повторить один, 0 = не трогать.
 * fill - число отсчётов динамика, ждущих в буфере USB. */
int audio_slip(uint32_t fill);

/* Громкость динамика из запроса Windows (1/256 дБ, диапазон -50..0 дБ) в проценты 0..100 для esp_codec_dev. */
int audio_vol_percent(int16_t db256, bool mute);

/* Уровень звука блока для экрана, 0..100: пик в «битах» (~6 дБ на бит), шкала от -54 до -6 дБ. Без float. */
uint8_t audio_level(const int16_t *samples, uint32_t n);

/* Сглаживание индикатора: вверх сразу, вниз плавно (четверть разницы за блок). */
uint8_t audio_level_smooth(uint8_t prev, uint8_t now);
