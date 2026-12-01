/* USB-устройство Hermes Desk: гарнитура (микрофон + динамик, UAC2) и COM-порт для экрана (CDC).
 * Дескрипторы собраны по examples/device/cdc_uac2 из TinyUSB, упрощены до одного формата 16 кГц, моно, 16 бит. */
#pragma once
#include "tinyusb.h"

/* Номера интерфейсов: порядок задан IAD-группами (аудио 0..2, CDC 3..4) */
enum {
    ITF_AUDIO_CONTROL = 0,
    ITF_AUDIO_STREAMING_SPK,
    ITF_AUDIO_STREAMING_MIC,
    ITF_CDC,
    ITF_CDC_DATA,
    ITF_TOTAL
};

/* Объекты аудиофункции (адреса внутри дескриптора) */
#define UAC2_ENTITY_CLOCK 0x04
#define UAC2_ENTITY_SPK_INPUT_TERMINAL 0x01
#define UAC2_ENTITY_SPK_FEATURE_UNIT 0x02
#define UAC2_ENTITY_SPK_OUTPUT_TERMINAL 0x03
#define UAC2_ENTITY_MIC_INPUT_TERMINAL 0x11
#define UAC2_ENTITY_MIC_OUTPUT_TERMINAL 0x13

/* Конечные точки: у ESP32-S3 пять IN и шесть OUT, номера 1..5 */
#define EP_SPK_OUT 0x01
#define EP_MIC_IN 0x81
#define EP_CDC_NOTIF 0x82
#define EP_CDC_OUT 0x03
#define EP_CDC_IN 0x83

/* Индексы строк: имена, которые Windows показывает в списках устройств */
#define STR_MIC 4
#define STR_SPK 5
#define STR_CDC 6

extern const tusb_desc_device_t hd_device_desc;
extern const char *hd_string_desc[];
extern const int hd_string_desc_count;
extern const uint8_t hd_config_desc[];
extern const unsigned hd_config_desc_len;
