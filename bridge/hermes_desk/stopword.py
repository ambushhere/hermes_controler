"""Русская стоп-фраза «Гермес, стоп»: офлайн-распознавание Vosk с грамматикой из одной фразы.

Звук никуда не отправляется: модель работает локально, наружу выходит только факт срабатывания.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from pathlib import Path
from typing import Callable

log = logging.getLogger(__name__)

PHRASE = "гермес стоп"
RATE = 16000
COOLDOWN_S = 2.0


_API_RANK = {"mme": 0, "windows directsound": 1, "windows wasapi": 2}   # MME сам пересчитывает частоту в 16 кГц


def pick_input_device(devices, hostapis, name: str) -> int | None:
    """Индекс входного устройства с именем, содержащим name. В Windows одно устройство видно
    через несколько звуковых API; берётся первое по рангу, иначе sounddevice отказывается выбирать по имени."""
    needle, best = name.lower(), None
    for index, dev in enumerate(devices):
        if dev.get("max_input_channels", 0) <= 0 or needle not in str(dev.get("name", "")).lower():
            continue
        api = dev.get("hostapi")
        api_name = str(hostapis[api]["name"]).lower() if isinstance(api, int) and 0 <= api < len(hostapis) else ""
        rank = _API_RANK.get(api_name, 3)
        if best is None or rank < best[0]:
            best = (rank, index)
    return None if best is None else best[1]


class StopListener:
    def __init__(self, recognizer, clock: Callable[[], float] = time.monotonic, phrase: str = PHRASE):
        self._rec = recognizer
        self._clock = clock
        self._phrase = phrase
        self._last_hit: float | None = None

    @classmethod
    def from_model(cls, model_dir: str | Path) -> "StopListener":
        import vosk

        vosk.SetLogLevel(-1)
        model = vosk.Model(str(model_dir))
        grammar = json.dumps([PHRASE, "[unk]"], ensure_ascii=False)
        return cls(vosk.KaldiRecognizer(model, RATE, grammar))

    def feed(self, pcm16: bytes) -> bool:
        """Скормить кусок звука (16 кГц, моно, int16). True - фраза только что прозвучала."""
        if not pcm16:
            return False
        if self._rec.AcceptWaveform(pcm16):
            heard = json.loads(self._rec.Result()).get("text", "")
        else:
            heard = json.loads(self._rec.PartialResult()).get("partial", "")
        if self._phrase not in heard:
            return False
        reset = getattr(self._rec, "Reset", None)       # иначе частичный результат держит фразу до паузы в речи
        if callable(reset):
            reset()
        now = self._clock()
        if self._last_hit is not None and now - self._last_hit < COOLDOWN_S:
            return False
        self._last_hit = now
        return True

    async def run(self, on_stop: Callable[[], None], device_name: str = "Hermes Desk") -> None:
        """Слушать микрофон девайса, пока задача не отменена. Нет устройства - ждать и пробовать снова."""
        import sounddevice as sd

        loop = asyncio.get_running_loop()
        last_message = None
        while True:
            queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=50)

            def put(chunk: bytes) -> None:
                if not queue.full():                      # переполнение: кусок звука теряется без шума в логе
                    queue.put_nowait(chunk)

            def callback(indata, frames, when, status):
                loop.call_soon_threadsafe(put, bytes(indata))

            try:
                index = pick_input_device(list(sd.query_devices()), list(sd.query_hostapis()), device_name)
                if index is None:
                    raise LookupError(f"microphone {device_name!r} not found")
                with sd.RawInputStream(samplerate=RATE, blocksize=RATE // 10, dtype="int16", channels=1,
                                       device=index, callback=callback):
                    log.info("stop phrase listener on %r (device %s)", device_name, index)
                    last_message = None
                    while True:
                        if self.feed(await queue.get()):
                            on_stop()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - устройство не найдено или отключено
                if str(exc) != last_message:              # одно и то же сообщение пишем один раз
                    log.info("stop listener waiting for microphone: %s", exc)
                    last_message = str(exc)
                await asyncio.sleep(5)
