#include "usb_composite.h"

#include "tusb.h"

#define HEADSET_MONO_DESC_LEN (TUD_AUDIO20_DESC_IAD_LEN                  \
    + TUD_AUDIO20_DESC_STD_AC_LEN + TUD_AUDIO20_DESC_CS_AC_LEN           \
    + TUD_AUDIO20_DESC_CLK_SRC_LEN                                       \
    + TUD_AUDIO20_DESC_INPUT_TERM_LEN + TUD_AUDIO20_DESC_FEATURE_UNIT_LEN(1) + TUD_AUDIO20_DESC_OUTPUT_TERM_LEN /* динамик */ \
    + TUD_AUDIO20_DESC_INPUT_TERM_LEN + TUD_AUDIO20_DESC_OUTPUT_TERM_LEN /* микрофон */ \
    + 2 * TUD_AUDIO20_DESC_STD_AS_LEN /* динамик: alt 0 и alt 1 */      \
    + TUD_AUDIO20_DESC_CS_AS_INT_LEN + TUD_AUDIO20_DESC_TYPE_I_FORMAT_LEN \
    + TUD_AUDIO20_DESC_STD_AS_ISO_EP_LEN + TUD_AUDIO20_DESC_CS_AS_ISO_EP_LEN \
    + 2 * TUD_AUDIO20_DESC_STD_AS_LEN /* микрофон: alt 0 и alt 1 */     \
    + TUD_AUDIO20_DESC_CS_AS_INT_LEN + TUD_AUDIO20_DESC_TYPE_I_FORMAT_LEN \
    + TUD_AUDIO20_DESC_STD_AS_ISO_EP_LEN + TUD_AUDIO20_DESC_CS_AS_ISO_EP_LEN)

#define EP_SZ TUD_AUDIO_EP_SIZE(false, 16000, 2, 1)      /* 16 отсчётов в кадр + запас на один: 34 байта */

#define VOL_CTRL (AUDIO20_CTRL_RW << AUDIO20_FEATURE_UNIT_CTRL_MUTE_POS | AUDIO20_CTRL_RW << AUDIO20_FEATURE_UNIT_CTRL_VOLUME_POS)

#define HEADSET_MONO_DESCRIPTOR()                                                                              \
    TUD_AUDIO20_DESC_IAD(ITF_AUDIO_CONTROL, 3, 0x00),                                                          \
    TUD_AUDIO20_DESC_STD_AC(ITF_AUDIO_CONTROL, 0x00, 2),                                                       \
    TUD_AUDIO20_DESC_CS_AC(0x0200, AUDIO20_FUNC_HEADSET,                                                       \
        TUD_AUDIO20_DESC_CLK_SRC_LEN + TUD_AUDIO20_DESC_FEATURE_UNIT_LEN(1) + TUD_AUDIO20_DESC_INPUT_TERM_LEN  \
        + TUD_AUDIO20_DESC_OUTPUT_TERM_LEN + TUD_AUDIO20_DESC_INPUT_TERM_LEN + TUD_AUDIO20_DESC_OUTPUT_TERM_LEN, \
        AUDIO20_CS_AS_INTERFACE_CTRL_LATENCY_POS),                                                              \
    /* Источник тактов: частота читается и не меняется (бит 1 = только чтение), готовность тоже */             \
    TUD_AUDIO20_DESC_CLK_SRC(UAC2_ENTITY_CLOCK, 3, 7, 0x00, 0x00),                                             \
    /* Динамик: USB -> регулятор громкости -> динамик */                                                        \
    TUD_AUDIO20_DESC_INPUT_TERM(UAC2_ENTITY_SPK_INPUT_TERMINAL, AUDIO_TERM_TYPE_USB_STREAMING, 0x00,           \
        UAC2_ENTITY_CLOCK, 0x01, AUDIO20_CHANNEL_CONFIG_NON_PREDEFINED, 0x00, 0, 0x00),                        \
    TUD_AUDIO20_DESC_FEATURE_UNIT(UAC2_ENTITY_SPK_FEATURE_UNIT, UAC2_ENTITY_SPK_INPUT_TERMINAL, 0x00,          \
        VOL_CTRL, VOL_CTRL),                                                                                    \
    TUD_AUDIO20_DESC_OUTPUT_TERM(UAC2_ENTITY_SPK_OUTPUT_TERMINAL, AUDIO_TERM_TYPE_OUT_GENERIC_SPEAKER, 0x00,   \
        UAC2_ENTITY_SPK_FEATURE_UNIT, UAC2_ENTITY_CLOCK, 0x0000, 0x00),                                       \
    /* Микрофон: микрофон -> USB */                                                                            \
    TUD_AUDIO20_DESC_INPUT_TERM(UAC2_ENTITY_MIC_INPUT_TERMINAL, AUDIO_TERM_TYPE_IN_GENERIC_MIC, 0x00,          \
        UAC2_ENTITY_CLOCK, 0x01, AUDIO20_CHANNEL_CONFIG_NON_PREDEFINED, 0x00, 0, 0x00),                        \
    TUD_AUDIO20_DESC_OUTPUT_TERM(UAC2_ENTITY_MIC_OUTPUT_TERMINAL, AUDIO_TERM_TYPE_USB_STREAMING, 0x00,         \
        UAC2_ENTITY_MIC_INPUT_TERMINAL, UAC2_ENTITY_CLOCK, 0x0000, 0x00),                                     \
    /* Поток динамика: alt 0 без полосы, alt 1 с данными */                                                    \
    TUD_AUDIO20_DESC_STD_AS_INT(ITF_AUDIO_STREAMING_SPK, 0x00, 0x00, STR_SPK),                                 \
    TUD_AUDIO20_DESC_STD_AS_INT(ITF_AUDIO_STREAMING_SPK, 0x01, 0x01, STR_SPK),                                 \
    TUD_AUDIO20_DESC_CS_AS_INT(UAC2_ENTITY_SPK_INPUT_TERMINAL, AUDIO20_CTRL_NONE, AUDIO20_FORMAT_TYPE_I,       \
        AUDIO20_DATA_FORMAT_TYPE_I_PCM, 1, AUDIO20_CHANNEL_CONFIG_NON_PREDEFINED, 0x00),                       \
    TUD_AUDIO20_DESC_TYPE_I_FORMAT(2, 16),                                                                     \
    TUD_AUDIO20_DESC_STD_AS_ISO_EP(EP_SPK_OUT, (uint8_t) (TUSB_XFER_ISOCHRONOUS | TUSB_ISO_EP_ATT_ADAPTIVE | TUSB_ISO_EP_ATT_DATA), EP_SZ, 0x01), \
    TUD_AUDIO20_DESC_CS_AS_ISO_EP(AUDIO20_CS_AS_ISO_DATA_EP_ATT_NON_MAX_PACKETS_OK, AUDIO20_CTRL_NONE,        \
        AUDIO20_CS_AS_ISO_DATA_EP_LOCK_DELAY_UNIT_MILLISEC, 0x0001),                                           \
    /* Поток микрофона */                                                                                      \
    TUD_AUDIO20_DESC_STD_AS_INT(ITF_AUDIO_STREAMING_MIC, 0x00, 0x00, STR_MIC),                                 \
    TUD_AUDIO20_DESC_STD_AS_INT(ITF_AUDIO_STREAMING_MIC, 0x01, 0x01, STR_MIC),                                 \
    TUD_AUDIO20_DESC_CS_AS_INT(UAC2_ENTITY_MIC_OUTPUT_TERMINAL, AUDIO20_CTRL_NONE, AUDIO20_FORMAT_TYPE_I,      \
        AUDIO20_DATA_FORMAT_TYPE_I_PCM, 1, AUDIO20_CHANNEL_CONFIG_NON_PREDEFINED, 0x00),                       \
    TUD_AUDIO20_DESC_TYPE_I_FORMAT(2, 16),                                                                     \
    TUD_AUDIO20_DESC_STD_AS_ISO_EP(EP_MIC_IN, (uint8_t) (TUSB_XFER_ISOCHRONOUS | TUSB_ISO_EP_ATT_ASYNCHRONOUS | TUSB_ISO_EP_ATT_DATA), EP_SZ, 0x01), \
    TUD_AUDIO20_DESC_CS_AS_ISO_EP(AUDIO20_CS_AS_ISO_DATA_EP_ATT_NON_MAX_PACKETS_OK, AUDIO20_CTRL_NONE,        \
        AUDIO20_CS_AS_ISO_DATA_EP_LOCK_DELAY_UNIT_UNDEFINED, 0x0000)

#define TOTAL_LEN (TUD_CONFIG_DESC_LEN + HEADSET_MONO_DESC_LEN + TUD_CDC_DESC_LEN)

const tusb_desc_device_t hd_device_desc = {
    .bLength = sizeof(tusb_desc_device_t),
    .bDescriptorType = TUSB_DESC_DEVICE,
    .bcdUSB = 0x0200,
    .bDeviceClass = TUSB_CLASS_MISC,               /* составное устройство с IAD-группами */
    .bDeviceSubClass = MISC_SUBCLASS_COMMON,
    .bDeviceProtocol = MISC_PROTOCOL_IAD,
    .bMaxPacketSize0 = CFG_TUD_ENDPOINT0_SIZE,
    .idVendor = 0x303A,                            /* как в sdkconfig.defaults: мост ищет порт по этим значениям */
    .idProduct = 0x4001,
    .bcdDevice = 0x0200,                           /* 2.00: версия с аудио, чтобы Windows не брала кэш старой конфигурации */
    .iManufacturer = 1,
    .iProduct = 2,
    .iSerialNumber = 3,
    .bNumConfigurations = 1,
};

const char *hd_string_desc[] = {
    (const char[]){0x09, 0x04},                    /* 0: язык, английский (США) */
    "Hermes Desk",                                 /* 1: производитель */
    "Hermes Desk",                                 /* 2: изделие */
    "HD0001",                                      /* 3: серийный номер, по нему мост находит порт */
    "Hermes Desk Microphone",                      /* STR_MIC */
    "Hermes Desk Speaker",                         /* STR_SPK */
    "Hermes Desk Control",                         /* STR_CDC */
};
const int hd_string_desc_count = sizeof hd_string_desc / sizeof hd_string_desc[0];

const uint8_t hd_config_desc[] = {
    TUD_CONFIG_DESCRIPTOR(1, ITF_TOTAL, 0, TOTAL_LEN, 0x00, 250),
    HEADSET_MONO_DESCRIPTOR(),
    TUD_CDC_DESCRIPTOR(ITF_CDC, STR_CDC, EP_CDC_NOTIF, 8, EP_CDC_OUT, EP_CDC_IN, 64),
};
const unsigned hd_config_desc_len = sizeof hd_config_desc;

_Static_assert(sizeof hd_config_desc == TOTAL_LEN, "длина дескриптора конфигурации не сходится с заявленной");
