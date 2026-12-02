#!/bin/sh
# Рендер экранов прошивки без платы (нужен gcc; на Windows - через WSL). LVGL берётся из
# firmware/managed_components (появляется после первой сборки idf.py). Кадры PPM -> /tmp/hd_screens,
# PNG для README: firmware/host/render/to_png.py (см. его docstring).
set -e
cd "$(dirname "$0")"
LV=../../managed_components/lvgl__lvgl
OBJ=/tmp/hd_lv_obj
OUT=${1:-/tmp/hd_screens}
CFLAGS="-std=gnu11 -O1 -w -DLV_CONF_INCLUDE_SIMPLE -I. -I$LV"
mkdir -p "$OBJ" "$OUT"
if [ ! -f "$OBJ/.done" ]; then
    find "$LV/src" -name '*.c' | xargs -P "$(nproc)" -I{} sh -c \
        'o="$0/$(echo "$1" | sed "s|.*/src/||; s|/|_|g; s|\.c$|.o|")"; gcc $2 -c "$1" -o "$o"' "$OBJ" {} "$CFLAGS"
    touch "$OBJ/.done"
fi
M=../../main
gcc $CFLAGS -Wall -o /tmp/hd_render render_screens.c $M/ui.c $M/ui_orb.c $M/ui_list.c $M/ui_ask.c \
    $M/ask_logic.c $M/proto.c $M/fonts/*.c "$OBJ"/*.o -lm
/tmp/hd_render "$OUT" ../../../protocol/samples idle listening working speaking multi ctx_warn stopped error ask
