#include "audio_logic.h"

#define VOL_RANGE_DB256 (50 * 256)

int audio_slip(uint32_t fill) {
    if (fill < AUDIO_FILL_LOW) return +1;
    if (fill > AUDIO_FILL_HIGH) return -1;
    return 0;
}

int audio_vol_percent(int16_t db256, bool mute) {
    if (mute) return 0;
    if (db256 >= 0) return 100;
    if (db256 <= -VOL_RANGE_DB256) return 0;
    return (100 * (VOL_RANGE_DB256 + db256)) / VOL_RANGE_DB256;   /* целочисленно, вниз */
}

uint8_t audio_level(const int16_t *samples, uint32_t n) {
    uint32_t peak = 0;
    for (uint32_t i = 0; i < n; i++) {
        int32_t v = samples[i];
        uint32_t a = (uint32_t) (v < 0 ? -v : v);
        if (a > peak) peak = a;
    }
    if (peak < 64) return 0;                          /* тише -54 дБ: тишина */
    uint32_t bits = 0;
    while ((peak >> bits) > 1) bits++;                /* 6..15: позиция старшего бита */
    uint32_t frac = bits >= 4 ? (peak >> (bits - 4)) & 15 : 0;   /* следующие 4 бита: дробная часть */
    uint32_t q = (bits - 6) * 16 + frac;              /* 0..143 при bits 6..14, дальше упор */
    uint32_t pct = q * 100 / (8 * 16);
    return (uint8_t) (pct > 100 ? 100 : pct);
}

uint8_t audio_level_smooth(uint8_t prev, uint8_t now) {
    if (now >= prev) return now;
    return (uint8_t) (prev - (prev - now + 3) / 4);
}
