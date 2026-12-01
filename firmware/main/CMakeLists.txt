idf_component_register(
    SRCS "app_main.c" "proto.c" "input.c" "ui.c"
         "audio_logic.c" "audio_io.c" "usb_audio.c" "usb_composite.c"
         "fonts/mono11.c" "fonts/mono12.c" "fonts/mono14b.c" "fonts/mono24b.c"
    INCLUDE_DIRS "."
)
