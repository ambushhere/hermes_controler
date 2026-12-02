"""Голосовые фразы: «Эй, Гермес» / "Hey Hermes" (начать запрос) и «Гермес, стоп» / "Hermes, stop" (прервать ход).

Офлайн-распознавание Vosk (vosk-model-small-ru или -en-us, по языку моста) БЕЗ грамматики: с грамматикой из нескольких слов модель
подгоняет любую речь под эти слова («Эй, послушай» превращалось в «эй гермес», фраза про Германию -
в «гермес гермес стоп»). Свободное распознавание с языковой моделью таких ошибок не давало; фразы ищутся
в его тексте по соседним словам. Звук никуда не отправляется: наружу выходит только имя сработавшей фразы.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import time
from pathlib import Path
from typing import Callable

log = logging.getLogger(__name__)

RATE = 16000
COOLDOWN_S = 2.0
WAKE, STOP = "wake", "stop"

# Порядок важен: в «эй гермес стоп» сработает стоп. Падеж «гермеса» распознаётся так же часто, как «гермес».
_W = r"(?<!\S)"
_E = r"(?!\S)"
# Английская модель пишет имя по-разному («hermes», «hermes'», «herme's»), допускаем хвост из букв и апострофа.
_HERMES_EN = r"her\s?mes[a-z']*"
PHRASES: dict[str, tuple[tuple[str, re.Pattern[str]], ...]] = {
    "ru": (
        (STOP, re.compile(_W + r"гермес[а-я]*\s+стоп" + _E)),
        (WAKE, re.compile(_W + r"эй\s+гермес[а-я]*" + _E)),
    ),
    "en": (
        (STOP, re.compile(_W + _HERMES_EN + r"\s+stop" + _E)),
        (WAKE, re.compile(_W + r"(?:hey|hay|hi)\s+" + _HERMES_EN + _E)),
    ),
}


def match_phrase(text: str, lang: str = "ru") -> str | None:
    """Имя фразы, найденной в распознанном тексте, иначе None."""
    text = " ".join(str(text).lower().replace("ё", "е").split())
    for name, pattern in PHRASES.get(lang, PHRASES["en"]):
        if pattern.search(text):
            return name
    return None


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


class PhraseListener:
    def __init__(self, recognizer, clock: Callable[[], float] = time.monotonic,
                 enabled: frozenset[str] = frozenset({WAKE, STOP}), make_recognizer=None, lang: str = "ru"):
        self._rec = recognizer
        self._lang = lang
        self._rate = RATE
        self._make_recognizer = make_recognizer          # rate -> recognizer; Vosk сам пересчитывает частоту
        self._clock = clock
        self._enabled = enabled
        self._last_hit: dict[str, float] = {}

    @classmethod
    def from_model(cls, model_dir: str | Path, **kw) -> "PhraseListener":
        import vosk

        vosk.SetLogLevel(-1)
        model = vosk.Model(str(model_dir))
        return cls(vosk.KaldiRecognizer(model, RATE), make_recognizer=lambda rate: vosk.KaldiRecognizer(model, rate), **kw)

    def _use_rate(self, rate: int) -> None:
        if rate != self._rate and self._make_recognizer is not None:
            self._rec, self._rate = self._make_recognizer(rate), rate

    def feed(self, pcm16: bytes) -> str | None:
        """Скормить кусок звука (16 кГц, моно, int16). Возвращает WAKE/STOP, если фраза только что прозвучала."""
        if not pcm16:
            return None
        if self._rec.AcceptWaveform(pcm16):
            heard = json.loads(self._rec.Result()).get("text", "")
        else:                                             # промежуточный результат: «эй гермес» видно через ~0,4 с
            heard = json.loads(self._rec.PartialResult()).get("partial", "")
        name = match_phrase(heard, self._lang)
        if name is None or name not in self._enabled:
            return None
        reset = getattr(self._rec, "Reset", None)       # иначе частичный результат держит фразу до паузы в речи
        if callable(reset):
            reset()
        now = self._clock()
        last = self._last_hit.get(name)
        if last is not None and now - last < COOLDOWN_S:
            return None
        self._last_hit[name] = now
        return name

    async def run(self, on_phrase: Callable[[str], None], device_name: str = "Hermes Desk") -> None:
        """Слушать микрофон девайса, пока задача не отменена. Нет устройства - ждать и пробовать снова.

        Открытие пробуется на 16 кГц и на родной частоте устройства (так открывает Hermes); после
        неудачного круга PortAudio переинициализируется: список устройств мог устареть (плату
        переподключили или перепрошили), а часть процессов получала `MME error 11` до повторной попытки."""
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

            errors = []
            try:
                index = pick_input_device(list(sd.query_devices()), list(sd.query_hostapis()), device_name)
                if index is None:
                    raise LookupError(f"microphone {device_name!r} not found")
                native = int(sd.query_devices(index).get("default_samplerate") or RATE)
                for rate in dict.fromkeys((RATE, native)):
                    try:
                        stream = sd.RawInputStream(samplerate=rate, blocksize=rate // 10, dtype="int16",
                                                   channels=1, device=index, callback=callback)
                    except Exception as exc:  # noqa: BLE001
                        errors.append(f"{rate} Hz: {exc}")
                        continue
                    self._use_rate(rate)
                    with stream:
                        log.info("phrase listener on %r (device %s, %d Hz): %s", device_name, index, rate,
                                 sorted(self._enabled))
                        last_message = None
                        while True:
                            name = self.feed(await queue.get())
                            if name:
                                on_phrase(name)
                raise OSError("; ".join(errors))
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - устройство не найдено или отключено
                if str(exc) != last_message:              # одно и то же сообщение пишем один раз
                    log.info("phrase listener waiting for microphone: %s", exc)
                    last_message = str(exc)
                await asyncio.sleep(5)
                with contextlib.suppress(Exception):      # свежий список устройств на следующий круг
                    sd._terminate()
                    sd._initialize()
