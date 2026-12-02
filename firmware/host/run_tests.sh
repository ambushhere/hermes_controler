#!/bin/sh
# Тесты логики прошивки на компьютере (нужен только gcc; на Windows - через WSL).
set -e
cd "$(dirname "$0")"
gcc -std=c11 -Wall -Wextra -Werror -O1 -fsanitize=address,undefined -o /tmp/hd_test_host test_host.c ../main/proto.c ../main/input.c ../main/audio_logic.c ../main/ask_logic.c ../main/hd_strings.c
/tmp/hd_test_host
