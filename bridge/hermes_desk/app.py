"""Мост Hermes Desk: шлюз Hermes -> состояние экрана -> девайс.

    python -m hermes_desk.app                 обычная работа (девайс по USB)
    python -m hermes_desk.app --simulate      окно-эмулятор экрана вместо девайса
    python -m hermes_desk.app --simulate --replay trace.jsonl   проиграть записанную трассу без Hermes
    python -m hermes_desk.app --print         печатать снимки в консоль (проверка связи с Hermes)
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

from .reducer import Reducer
from .snapshot import Snapshot

log = logging.getLogger("hermes_desk")

HINT_S = 4.0
WAKE_HINT = "голос выкл: /voice on"       # Hermes отказывает в записи (код 4015), пока голосовой режим не включён


class Bridge:
    """Связывает события шлюза, девайса и стоп-фразы с состоянием экрана."""

    def __init__(self, gateway, clock: Callable[[], float] = time.monotonic):
        self.gateway = gateway
        self.reducer = Reducer()
        self._clock = clock
        self._session: str | None = None
        self._hint: tuple[str, float] | None = None
        self._tasks: set[asyncio.Task] = set()

    # --- шлюз ------------------------------------------------------------------
    def on_gateway_event(self, kind: str, payload: dict) -> None:
        self.reducer.apply(kind, payload, self._clock())

    def on_gateway_status(self, ok: bool) -> None:
        self.reducer.set_gateway_ok(ok)

    def on_session(self, session_id: str) -> None:
        if self._session is not None and session_id != self._session:
            self.reducer.reset()
        self._session = session_id

    # --- девайс и голос --------------------------------------------------------
    def on_device_event(self, event: dict) -> None:
        kind = event.get("ev")
        if kind == "tap":
            self._spawn(self._tap())
        elif kind == "hold":
            self._spawn(self.gateway.interrupt())
        elif kind == "audio":
            mic, spk = event.get("mic"), event.get("spk")
            if isinstance(mic, bool) and isinstance(spk, bool):
                self.reducer.set_audio(mic, spk, self._clock())
        elif kind == "hello":
            log.info("device firmware %s", event.get("fw"))

    def on_stop_phrase(self) -> None:
        log.info("stop phrase heard")
        self._spawn(self.gateway.interrupt())

    async def _tap(self) -> None:
        if not await self.gateway.record():
            self._hint = (WAKE_HINT, self._clock() + HINT_S)

    def _spawn(self, coro) -> None:
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # --- экран -----------------------------------------------------------------
    def snapshot(self) -> Snapshot:
        now = self._clock()
        snap = self.reducer.snapshot(now)
        if self._hint and snap.state != "error":
            if now < self._hint[1]:
                snap.last = self._hint[0]
            else:
                self._hint = None
        return snap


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

    bridge = Bridge(None)
    bridge.gateway = Gateway(bridge.on_gateway_event, bridge.on_gateway_status, on_session=bridge.on_session)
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

    if not args.no_stop_phrase and not args.print:
        from .install import model_dir
        from .stopword import StopListener

        if model_dir().exists():
            try:
                listener = StopListener.from_model(model_dir())
                jobs.append(("stopword", lambda: listener.run(bridge.on_stop_phrase, device_name=args.mic)))
            except Exception as exc:  # noqa: BLE001 - без vosk мост работает, просто без стоп-фразы
                log.warning("stop phrase disabled: %s", exc)
        else:
            log.warning("stop phrase model not installed (%s): run python -m hermes_desk.install", model_dir())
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
    parser.add_argument("--simulate", action="store_true", help="окно-эмулятор экрана вместо девайса")
    parser.add_argument("--replay", metavar="TRACE", help="проиграть записанную трассу (вместе с --simulate)")
    parser.add_argument("--speed", type=float, default=1.0)
    parser.add_argument("--print", action="store_true", help="печатать снимки в консоль")
    parser.add_argument("--mic", default="Hermes Desk", help="имя микрофона для стоп-фразы")
    parser.add_argument("--no-stop-phrase", action="store_true")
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
