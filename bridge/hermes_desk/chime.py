"""Звук «ответ готов» на динамике платы - тот же, что у Hermes Desktop.

Hermes Desktop синтезирует сигнал в WebAudio (apps/desktop/src/lib/completion-sound.ts, 14 вариантов,
по умолчанию 1 «Two-note comfort»). Здесь лежат те же варианты, отрендеренные из этого кода
(bridge/tools/render_chimes.py) в WAV 16 кГц и приведённые к пику -4.4 дБ: у Desktop пик около -30 дБ,
на маленьком динамике платы его почти не слышно.

Сигнал звучит на `message.complete` любой видимой сессии; одна и та же сессия - не чаще раза в 2 с.
Новый запрос агента (подтверждение, уточнение) - тот же сигнал дважды подряд: «нужен ты», а не «готово».
"""
from __future__ import annotations

import logging
import threading
import time
import wave
from pathlib import Path
from typing import Callable

log = logging.getLogger(__name__)

SOUNDS = Path(__file__).with_name("sounds")
DEFAULT_VARIANT = 1
VARIANTS = range(1, 15)
REPEAT_S = 2.0
ATTENTION_GAP_S = 0.12
_API_RANK = {"mme": 0, "windows directsound": 1, "windows wasapi": 2}


def sound_path(variant: int) -> Path:
    return SOUNDS / f"chime_{variant:02d}.wav"


def load(variant: int) -> tuple[bytes, int]:
    with wave.open(str(sound_path(variant)), "rb") as w:
        return w.readframes(w.getnframes()), w.getframerate()


def pick_output_device(devices, hostapis, name: str) -> int | None:
    """Индекс выхода с именем, содержащим name (MME первым: сам пересчитывает частоту)."""
    needle, best = name.lower(), None
    for index, dev in enumerate(devices):
        if dev.get("max_output_channels", 0) <= 0 or needle not in str(dev.get("name", "")).lower():
            continue
        api = dev.get("hostapi")
        api_name = str(hostapis[api]["name"]).lower() if isinstance(api, int) and 0 <= api < len(hostapis) else ""
        rank = _API_RANK.get(api_name, 3)
        if best is None or rank < best[0]:
            best = (rank, index)
    return None if best is None else best[1]


def _play_sounddevice(pcm: bytes, rate: int, device_name: str) -> None:
    import sounddevice as sd

    index = pick_output_device(list(sd.query_devices()), list(sd.query_hostapis()), device_name)
    if index is None:
        raise LookupError(f"speaker {device_name!r} not found")
    with sd.RawOutputStream(samplerate=rate, channels=1, dtype="int16", device=index) as stream:
        stream.write(pcm)


class Chime:
    """Проиграть сигнал в фоне. player(pcm, rate, device) - для тестов."""

    def __init__(self, variant: int = DEFAULT_VARIANT, device_name: str = "Hermes Desk",
                 player: Callable[[bytes, int, str], None] = _play_sounddevice,
                 clock: Callable[[], float] = time.monotonic, background: bool = True):
        self.enabled = variant in VARIANTS
        self._device = device_name
        self._player = player
        self._clock = clock
        self._background = background
        self._last: dict[str, float] = {}
        self._sound = load(variant) if self.enabled else None
        self._double = None
        if self._sound is not None:
            pcm, rate = self._sound
            gap = b"\x00\x00" * int(rate * ATTENTION_GAP_S)
            self._double = (pcm + gap + pcm, rate)

    def turn_done(self, session_id: str | None) -> bool:
        """Ход в сессии закончился. True, если сигнал запущен."""
        return self._ring("done:" + (session_id or ""), self._sound)

    def attention(self, session_id: str | None) -> bool:
        """Агент ждёт решения человека (новый запрос). True, если сигнал запущен."""
        return self._ring("ask:" + (session_id or ""), self._double)

    def _ring(self, key: str, sound) -> bool:
        if not self.enabled:
            return False
        now = self._clock()
        if now - self._last.get(key, -REPEAT_S) < REPEAT_S:      # повтор того же события - тихо
            return False
        self._last[key] = now
        if self._background:
            threading.Thread(target=self._play, args=(sound,), name="chime", daemon=True).start()
        else:
            self._play(sound)
        return True

    def _play(self, sound) -> None:
        pcm, rate = sound
        try:
            self._player(pcm, rate, self._device)
        except Exception as exc:  # noqa: BLE001 - нет динамика - нет звука, мост работает дальше
            log.warning("chime failed: %s", exc)
