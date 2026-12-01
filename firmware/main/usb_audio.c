#include "usb_audio.h"

#include "audio_logic.h"
#include "esp_log.h"
#include "tusb.h"
#include "usb_composite.h"

static const char *TAG = "usb_audio";

#define VOLUME_MIN_DB256 (-50 * 256)
#define VOLUME_MAX_DB256 0

static volatile bool mic_on, spk_on;
static volatile int8_t spk_mute;
static volatile int16_t spk_volume = -12 * 256;       /* до первого запроса Windows: -12 дБ */
static volatile uint32_t control_version;

bool usb_audio_mic_streaming(void) { return mic_on; }
bool usb_audio_spk_streaming(void) { return spk_on; }

void usb_audio_get_spk_control(int16_t *db256, bool *mute, uint32_t *version) {
    *db256 = spk_volume;
    *mute = spk_mute != 0;
    *version = control_version;
}

/* ---- запросы к источнику тактов: частота одна, 16 кГц, менять нельзя ---- */
static bool clock_get(uint8_t rhport, tusb_control_request_t const *req) {
    uint8_t const sel = TU_U16_HIGH(req->wValue);
    if (sel == AUDIO20_CS_CTRL_SAM_FREQ) {
        if (req->bRequest == AUDIO20_CS_REQ_CUR) {
            audio20_control_cur_4_t cur = {(int32_t) tu_htole32(AUDIO_RATE_HZ)};
            return tud_audio_buffer_and_schedule_control_xfer(rhport, req, &cur, sizeof cur);
        }
        if (req->bRequest == AUDIO20_CS_REQ_RANGE) {
            audio20_control_range_4_n_t(1) range = {.wNumSubRanges = tu_htole16(1)};
            range.subrange[0].bMin = AUDIO_RATE_HZ;
            range.subrange[0].bMax = AUDIO_RATE_HZ;
            range.subrange[0].bRes = 0;
            return tud_audio_buffer_and_schedule_control_xfer(rhport, req, &range, sizeof range);
        }
    } else if (sel == AUDIO20_CS_CTRL_CLK_VALID && req->bRequest == AUDIO20_CS_REQ_CUR) {
        audio20_control_cur_1_t valid = {.bCur = 1};
        return tud_audio_buffer_and_schedule_control_xfer(rhport, req, &valid, sizeof valid);
    }
    return false;
}

static bool clock_set(tusb_control_request_t const *req, uint8_t const *buf) {
    if (TU_U16_HIGH(req->wValue) != AUDIO20_CS_CTRL_SAM_FREQ || req->bRequest != AUDIO20_CS_REQ_CUR) return false;
    if (req->wLength != sizeof(audio20_control_cur_4_t)) return false;
    return (uint32_t) ((audio20_control_cur_4_t const *) buf)->bCur == AUDIO_RATE_HZ;   /* другую частоту не принимаем */
}

/* ---- громкость и mute динамика ---- */
static bool feature_get(uint8_t rhport, tusb_control_request_t const *req) {
    uint8_t const sel = TU_U16_HIGH(req->wValue);
    if (sel == AUDIO20_FU_CTRL_MUTE && req->bRequest == AUDIO20_CS_REQ_CUR) {
        audio20_control_cur_1_t cur = {.bCur = spk_mute};
        return tud_audio_buffer_and_schedule_control_xfer(rhport, req, &cur, sizeof cur);
    }
    if (sel == AUDIO20_FU_CTRL_VOLUME) {
        if (req->bRequest == AUDIO20_CS_REQ_RANGE) {
            audio20_control_range_2_n_t(1) range = {.wNumSubRanges = tu_htole16(1)};
            range.subrange[0].bMin = tu_htole16(VOLUME_MIN_DB256);
            range.subrange[0].bMax = tu_htole16(VOLUME_MAX_DB256);
            range.subrange[0].bRes = tu_htole16(256);
            return tud_audio_buffer_and_schedule_control_xfer(rhport, req, &range, sizeof range);
        }
        if (req->bRequest == AUDIO20_CS_REQ_CUR) {
            audio20_control_cur_2_t cur = {.bCur = tu_htole16(spk_volume)};
            return tud_audio_buffer_and_schedule_control_xfer(rhport, req, &cur, sizeof cur);
        }
    }
    return false;
}

static bool feature_set(tusb_control_request_t const *req, uint8_t const *buf) {
    uint8_t const sel = TU_U16_HIGH(req->wValue);
    if (req->bRequest != AUDIO20_CS_REQ_CUR) return false;
    if (sel == AUDIO20_FU_CTRL_MUTE && req->wLength == sizeof(audio20_control_cur_1_t)) {
        spk_mute = ((audio20_control_cur_1_t const *) buf)->bCur;
    } else if (sel == AUDIO20_FU_CTRL_VOLUME && req->wLength == sizeof(audio20_control_cur_2_t)) {
        spk_volume = ((audio20_control_cur_2_t const *) buf)->bCur;
    } else {
        return false;
    }
    control_version++;
    return true;
}

bool tud_audio_get_req_entity_cb(uint8_t rhport, tusb_control_request_t const *req) {
    uint8_t const entity = TU_U16_HIGH(req->wIndex);
    if (entity == UAC2_ENTITY_CLOCK) return clock_get(rhport, req);
    if (entity == UAC2_ENTITY_SPK_FEATURE_UNIT) return feature_get(rhport, req);
    return false;
}

bool tud_audio_set_req_entity_cb(uint8_t rhport, tusb_control_request_t const *req, uint8_t *buf) {
    (void) rhport;
    uint8_t const entity = TU_U16_HIGH(req->wIndex);
    if (entity == UAC2_ENTITY_CLOCK) return clock_set(req, buf);
    if (entity == UAC2_ENTITY_SPK_FEATURE_UNIT) return feature_set(req, buf);
    return false;
}

/* ---- включение и выключение потоков ---- */
bool tud_audio_set_itf_cb(uint8_t rhport, tusb_control_request_t const *req) {
    (void) rhport;
    uint8_t const itf = tu_u16_low(req->wIndex), alt = tu_u16_low(req->wValue);
    if (itf == ITF_AUDIO_STREAMING_SPK) spk_on = alt != 0;
    if (itf == ITF_AUDIO_STREAMING_MIC) mic_on = alt != 0;
    ESP_EARLY_LOGI(TAG, "interface %u alt %u", itf, alt);
    return true;
}

bool tud_audio_set_itf_close_ep_cb(uint8_t rhport, tusb_control_request_t const *req) {
    (void) rhport;
    uint8_t const itf = tu_u16_low(req->wIndex), alt = tu_u16_low(req->wValue);
    if (alt == 0) {
        if (itf == ITF_AUDIO_STREAMING_SPK) spk_on = false;
        if (itf == ITF_AUDIO_STREAMING_MIC) mic_on = false;
    }
    return true;
}
