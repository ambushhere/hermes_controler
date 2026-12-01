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
