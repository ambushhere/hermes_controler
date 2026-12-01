/* Колбэки USB-аудио (запросы Windows) и состояние потоков. Сами отсчёты гоняет audio_io.c. */
#pragma once
#include <stdbool.h>
#include <stdint.h>

/* Включил ли Windows поток микрофона / динамика (alt-настройка интерфейса не нулевая) */
bool usb_audio_mic_streaming(void);
bool usb_audio_spk_streaming(void);

/* Громкость динамика от Windows: 1/256 дБ и mute; version растёт при каждом изменении */
void usb_audio_get_spk_control(int16_t *db256, bool *mute, uint32_t *version);
