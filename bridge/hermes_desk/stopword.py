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
        now = self._clock()
        if self._last_hit is not None and now - self._last_hit < COOLDOWN_S:
            return False
        self._last_hit = now
        return True

    async def run(self, on_stop: Callable[[], None], device_name: str = "Hermes Desk") -> None:
        """Слушать микрофон девайса, пока задача не отменена. Нет устройства - ждать и пробовать снова."""
        import sounddevice as sd

        loop = asyncio.get_running_loop()
        while True:
            queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=50)

            def callback(indata, frames, when, status):
                try:
                    loop.call_soon_threadsafe(queue.put_nowait, bytes(indata))
                except Exception:  # noqa: BLE001 - очередь полна или цикл закрыт: кусок теряется
                    pass

            try:
                with sd.RawInputStream(samplerate=RATE, blocksize=RATE // 10, dtype="int16", channels=1,
                                       device=device_name, callback=callback):
                    log.info("stop phrase listener on %r", device_name)
                    while True:
                        if self.feed(await queue.get()):
                            on_stop()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - устройство не найдено или отключено
                log.info("stop listener waiting for microphone: %s", exc)
                await asyncio.sleep(5)
