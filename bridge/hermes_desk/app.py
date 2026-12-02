"""Hermes Desk bridge: Hermes gateway -> screen state -> device.

    python -m hermes_desk.app                 normal run (device over USB)
    python -m hermes_desk.app --simulate      screen simulator window instead of the device
    python -m hermes_desk.app --simulate --replay trace.jsonl   replay a recorded trace without Hermes
    python -m hermes_desk.app --print         print snapshots to the console (checks the link to Hermes)
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import logging.handlers
import sys
import threading
import time
from typing import Callable

from .asks import AskBook
from . import i18n
from .i18n import tr
from .gateway import BUSY, BUSY_STATUSES, FAILED, RECORDING, VOICE_OFF
from .reducer import Reducer
from .snapshot import THEMES, SessionRow, Snapshot
from .stopword import STOP, WAKE

log = logging.getLogger("hermes_desk")

HINT_S = 4.0
# Подсказки (строки i18n): voice off - Hermes отказывает в записи (код 4015), пока голосовой режим не включён;
# mic busy - запись держит wake word Hermes Desktop (reason wake_owned); respond failed - шлюз отказал в
# approval.respond / clarify.respond.
HINTS = {VOICE_OFF: "hint_voice_off", BUSY: "hint_mic_busy"}
ASK_EVENTS = ("approval.request", "clarify.request", "approval.settled", "clarify.settled", "message.complete")
TRANSCRIPT_WAIT_S = 180.0                  # дольше любой записи (voice.max_recording_seconds = 120) плюс распознавание
ROW_ACT = ("idle", "listening", "speaking", "stopped", "error")     # состояние строки -> строка i18n row_*


def session_title(row: dict, fallback: str = "", lang: str = "ru") -> str:
    for key in ("title", "preview"):
        if isinstance(row.get(key), str) and row[key].strip():
            return row[key]
    return fallback or tr(lang, "untitled")


class Bridge:
    """Связывает события шлюза, девайса и стоп-фразы с состоянием экрана."""

    def __init__(self, gateway, clock: Callable[[], float] = time.monotonic, lang: str = "ru"):
        self.gateway = gateway
        self.lang = lang                               # язык экрана (i18n.py); прошивка получает его в снимке
        self.reducer = Reducer(lang)                       # сессия в фокусе: подробно на экране, в неё идёт голос
        self.others: dict[str, Reducer] = {}           # остальные видимые сессии: строка в списке
        self._listing: list[dict] = []
        self.chime = None                              # звук «ответ готов» (chime.Chime), включает main
        self.theme = "orb"                             # тема экрана; свайп по экрану листает THEMES
        self.on_theme: Callable[[str], None] | None = None   # сохранить выбор (main пишет в settings.json)
        self._gateway_ok = True
        self._clock = clock
        self._session: str | None = None
        self._hint: tuple[str, float] | None = None
        self._tasks: set[asyncio.Task] = set()
        self._transcript_until: float | None = None   # мост сам начал запись и ждёт её текст
        self.asks = AskBook(lang=lang)                 # открытые запросы агента во всех видимых сессиях

    def set_lang(self, lang: str) -> None:
        self.lang = self.asks.lang = lang
        for reducer in (self.reducer, *self.others.values()):
            reducer.lang = lang

    # --- шлюз ------------------------------------------------------------------
    def on_gateway_event(self, kind: str, payload: dict) -> None:
        self.reducer.apply(kind, payload, self._clock())
        if kind in ASK_EVENTS and self._session is not None:
            self._on_ask_event(self._session, kind, payload)
        if kind == "message.complete" and self.chime is not None:
            self.chime.turn_done(self._session)
        if kind == "voice.transcript":
            self._on_transcript(payload)

    def _on_transcript(self, payload: dict) -> None:
        """Текст записи, начатой мостом, отправляется в сессию: окно Desktop его не получает (событие
        приходит тому, кто вызвал voice.record). Чужие записи мост не трогает."""
        waiting, self._transcript_until = self._transcript_until, None
        if waiting is None or self._clock() > waiting or not isinstance(payload, dict):
            return
        text = payload.get("text")
        if payload.get("stop_phrase") or payload.get("no_speech_limit") or not isinstance(text, str) or not text.strip():
            return
        log.info("voice command: %r", text)
        self._spawn(self.gateway.submit(text.strip()))

    def _on_ask_event(self, sid: str, kind: str, payload: dict) -> None:
        if kind.endswith(".request"):
            ask = self.asks.add(sid, kind.split(".")[0], payload, self._clock())
            if ask is not None:
                log.info("%s %s in %s: %r", ask.kind, ask.prompt_id, sid, ask.text)
                if self.chime is not None:
                    self.chime.attention(sid)
        elif kind.endswith(".settled"):
            self.asks.settle(sid, payload)
        else:                                          # ход кончился: его запросы больше не ждут ответа
            self.asks.drop_session(sid)

    def on_gateway_status(self, ok: bool) -> None:
        self._gateway_ok = bool(ok)
        self.reducer.set_gateway_ok(ok)
        if not ok:
            self.asks.clear()                          # после переподключения session.resume вернёт открытые

    def on_session(self, session_id: str) -> None:
        """Фокус перешёл на другую сессию: её reducer (если за ней уже следили) становится главным."""
        if self._session is not None and session_id != self._session:
            self.others[self._session] = self.reducer
            self.reducer = self.others.pop(session_id, None) or Reducer(self.lang)
            self.reducer.set_gateway_ok(self._gateway_ok)
        self._session = session_id

    def on_listing(self, rows: list[dict]) -> None:
        self._listing = [r for r in rows if isinstance(r, dict) and r.get("id")]
        keep = {r["id"] for r in self._listing}
        for sid in list(self.others):                  # сессии, ушедшие из списка, больше не нужны
            if sid not in keep:
                del self.others[sid]
        if self._listing:
            self.asks.keep_sessions(keep | ({self._session} if self._session else set()))

    def on_other_event(self, session_id: str, kind: str, payload: dict) -> None:
        reducer = self.others.get(session_id)
        if reducer is None:
            reducer = self.others[session_id] = Reducer(self.lang)
        reducer.apply(kind, payload, self._clock())
        if kind in ASK_EVENTS:
            self._on_ask_event(session_id, kind, payload)
        if kind == "message.complete" and self.chime is not None:
            self.chime.turn_done(session_id)

    # --- девайс и голос --------------------------------------------------------
    def on_device_event(self, event: dict) -> None:
        kind = event.get("ev")
        if kind == "tap":
            self._spawn(self._listen())
        elif kind == "hold":
            self._spawn(self.gateway.interrupt())
        elif kind == "audio":
            mic, spk = event.get("mic"), event.get("spk")
            if isinstance(mic, bool) and isinstance(spk, bool):
                self.reducer.set_audio(mic, spk, self._clock())
        elif kind == "swipe":
            step = -1 if event.get("dir") == "left" else 1
            self.theme = THEMES[(THEMES.index(self.theme) + step) % len(THEMES)] if self.theme in THEMES else THEMES[0]
            log.info("theme -> %s", self.theme)
            if self.on_theme is not None:
                self.on_theme(self.theme)
        elif kind == "choose":
            self._choose(event)
        elif kind == "hello":
            log.info("device firmware %s", event.get("fw"))

    def _choose(self, event: dict) -> None:
        """Тап по кнопке карточки. Отвечаем только на карточку, которая сейчас на экране, и только
        вариантом с этой карточки: устаревший тап (карточка уже сменилась) ничего не делает."""
        ask = self.asks.current(self._clock())
        if ask is None or ask.busy or event.get("id") != ask.wire_id:
            log.info("choose ignored: %s (on screen: %s)", event, ask.wire_id if ask else None)
            return
        value = ask.value(event.get("choice"))
        if value is None:
            log.info("choose ignored: unknown choice %r", event.get("choice"))
            return
        ask.busy = True
        self._spawn(self._respond(ask, value))

    async def _respond(self, ask, value: str) -> None:
        log.info("device answered %s %s in %s: %r", ask.kind, ask.prompt_id, ask.sid, value)
        status = await self.gateway.respond(ask.sid, ask.prompt_id, ask.generation, ask.kind, value)
        ask.busy = False
        if status == FAILED:
            self._hint = (tr(self.lang, "hint_respond_failed"), self._clock() + HINT_S)
        else:                                          # принято или запроса уже нет: карточка гаснет сразу
            self.asks.remove(ask)

    def on_phrase(self, name: str) -> None:
        if name == STOP:
            self.on_stop_phrase()
        elif name == WAKE:
            log.info("wake phrase heard")
            self._spawn(self._listen())

    def on_stop_phrase(self) -> None:
        log.info("stop phrase heard")
        self._spawn(self.gateway.interrupt())

    async def _listen(self) -> None:
        """Тап или «Эй, Гермес»: Hermes записывает фразу, её текст мост отправит в сессию."""
        if self._transcript_until is not None and self._clock() < self._transcript_until:
            return                                         # запись уже идёт
        self._transcript_until = self._clock() + TRANSCRIPT_WAIT_S
        status = await self.gateway.record()
        if status == RECORDING:
            self.reducer.apply("wake.detected", {}, self._clock())     # экран сразу показывает «слушаю»
            return
        self._transcript_until = None
        self._hint = (tr(self.lang, HINTS.get(status, "hint_no_record")), self._clock() + HINT_S)

    def _spawn(self, coro) -> None:
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # --- экран -----------------------------------------------------------------
    def snapshot(self) -> Snapshot:
        now = self._clock()
        ask = self.asks.current(now) if self._gateway_ok else None
        # Карточка запроса перекрывает тему, и экран показывает сессию, которая спрашивает (голос и
        # тап по-прежнему идут в сессию фокуса шлюза).
        shown = ask.sid if ask is not None and ask.sid in self.others else self._session
        snap = (self.others[shown] if shown != self._session else self.reducer).snapshot(now)
        if self._hint and snap.state != "error":
            if now < self._hint[1]:
                snap.last = self._hint[0]
            else:
                self._hint = None
        snap.title, snap.sess = self._rows(snap, now, shown)
        snap.theme = self.theme
        snap.lang = self.lang
        if ask is not None:
            snap.ask = ask.to_ask()
        return snap

    def _rows(self, focus: Snapshot, now: float, shown: str | None = None) -> tuple[str, list[SessionRow]]:
        """Название показанной сессии и список видимых сессий (показанная - первой)."""
        shown = self._session if shown is None else shown
        title, rows = "", []
        for row in self._listing:
            sid = row["id"]
            if sid == shown:
                snap = focus
            elif sid == self._session:
                snap = self.reducer.snapshot(now)
            elif sid in self.others:
                snap = self.others[sid].snapshot(now)
            else:
                snap = Snapshot(state="working" if row.get("status") in BUSY_STATUSES else "idle")
            prompts = getattr(self.gateway, "prompts", None) or {}
            name = session_title(row, prompts.get(sid) or snap.task, self.lang)
            if snap.state == "working":
                act = snap.feed[-1].tool if snap.feed else tr(self.lang, "row_working")
            else:
                act = tr(self.lang, "row_" + snap.state) if snap.state in ROW_ACT else ""
            item = SessionRow(name, snap.state, act, snap.step if snap.state == "working" else 0, sid == shown)
            if item.sel:
                title = name
                rows.insert(0, item)
            else:
                rows.append(item)
        return title, rows


async def supervise(name: str, factory, sleep=asyncio.sleep) -> None:
    """Запустить задачу и перезапускать после любой ошибки (пауза 2, 4, 8 ... 30 с), записывая её в лог.

    Без этого одна неожиданная ошибка тихо завершала бы весь мост: под pythonw нет ни консоли, ни перезапуска."""
    delay = 2
    while True:
        try:
            await factory()
            return
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception("job %r crashed; restarting in %s s", name, delay)
            await sleep(delay)
            delay = min(delay * 2, 30)


def _setup_logging(verbose: bool) -> None:
    from .install import data_dir

    data_dir().mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = [logging.handlers.RotatingFileHandler(
        data_dir() / "bridge.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")]
    if verbose and sys.stderr is not None:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, handlers=handlers, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


async def _run(args) -> None:
    from .gateway import Gateway
    from .link import DeviceLink

    from .install import load_settings, save_settings
    settings = load_settings()
    if args.theme:
        settings["theme"] = args.theme
    if args.lang:
        settings["lang"] = i18n.norm(args.lang)
    if args.theme or args.lang:
        save_settings(settings)
    lang = i18n.resolve(None, settings)
    log.info("language: %s", lang)
    bridge = Bridge(None, lang=lang)
    bridge.theme = settings.get("theme") if settings.get("theme") in THEMES else THEMES[0]
    bridge.on_theme = lambda theme: save_settings({**load_settings(), "theme": theme})
    if not args.simulate and args.chime:
        from .chime import Chime
        bridge.chime = Chime(args.chime)
    bridge.gateway = Gateway(bridge.on_gateway_event, bridge.on_gateway_status, on_session=bridge.on_session,
                             on_listing=bridge.on_listing, on_other=bridge.on_other_event)
    jobs = [("gateway", bridge.gateway.run)]

    if args.print:
        async def printer():
            last = None
            while True:
                line = bridge.snapshot().to_line()
                if line != last:
                    sys.stdout.write(line.decode("utf-8"))
                    sys.stdout.flush()
                    last = line
                await asyncio.sleep(0.2)
        jobs.append(("printer", printer))
    if args.simulate:
        from . import simulator

        loop = asyncio.get_running_loop()
        threading.Thread(target=simulator.run_window, daemon=True, kwargs={
            "get_snapshot": bridge.snapshot,
            "on_event": lambda ev: loop.call_soon_threadsafe(bridge.on_device_event, ev)}).start()
    elif not args.print:
        jobs.append(("device", DeviceLink(bridge.snapshot, bridge.on_device_event).run))

    phrases = frozenset(name for name, off in ((STOP, args.no_stop_phrase), (WAKE, args.no_wake_phrase)) if not off)
    if phrases and not args.print:
        from .install import model_dir
        from .stopword import PhraseListener

        if model_dir(lang).exists():
            try:
                listener = PhraseListener.from_model(model_dir(lang), enabled=phrases, lang=lang)
                jobs.append(("phrases", lambda: listener.run(bridge.on_phrase, device_name=args.mic)))
            except Exception as exc:  # noqa: BLE001 - без vosk мост работает, просто без голосовых фраз
                log.warning("voice phrases disabled: %s", exc)
        else:
            log.warning("voice phrase model not installed (%s): run python -m hermes_desk.install", model_dir(lang))
    await asyncio.gather(*(supervise(name, factory) for name, factory in jobs))


def _replay(path: str, speed: float) -> None:
    from . import simulator

    current = {"snap": Snapshot()}

    def player():
        for delay, snap in simulator.replay(path):
            time.sleep(min(delay, 5.0) / speed)
            current["snap"] = snap

    threading.Thread(target=player, daemon=True).start()
    simulator.run_window(lambda: current["snap"], lambda ev: print("device event:", ev))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--simulate", action="store_true", help="screen simulator window instead of the device")
    parser.add_argument("--replay", metavar="TRACE", help="replay a recorded trace (with --simulate)")
    parser.add_argument("--speed", type=float, default=1.0)
    parser.add_argument("--print", action="store_true", help="print snapshots to the console")
    parser.add_argument("--mic", default="Hermes Desk", help="microphone for the wake and stop phrases")
    parser.add_argument("--no-stop-phrase", action="store_true", help='don\'t listen for "Hermes, stop"')
    parser.add_argument("--no-wake-phrase", action="store_true", help='don\'t listen for "Hey Hermes"')
    parser.add_argument("--chime", type=int, default=1, metavar="N",
                        help="'answer ready' sound on the board speaker, as in Hermes Desktop: 1-14, 0 = off")
    parser.add_argument("--theme", choices=THEMES, help="screen theme (remembered); on the board: swipe left/right")
    parser.add_argument("--lang", choices=i18n.LANGS,
                        help="screen and voice language (remembered); default: Windows display language")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()
    _setup_logging(args.verbose)
    if args.replay:
        _replay(args.replay, args.speed)
        return
    try:
        asyncio.run(_run(args))
    except KeyboardInterrupt:
        pass
    except Exception:  # noqa: BLE001 - под pythonw консоли нет: причина остановки должна попасть в лог
        log.exception("bridge stopped by an unexpected error")
        raise


if __name__ == "__main__":
    main()
