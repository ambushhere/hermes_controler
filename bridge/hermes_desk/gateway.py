"""Клиент шлюза Hermes: зритель активной сессии Hermes Desktop.

Подключение делает собственный клиент Hermes (hermes_cli.gateway_client.connect_gateway):
он получает одноразовый тикет через локальный управляющий сокет и открывает /api/ws.
Мост работает в своём venv (Python той же версии 3.11, что у Hermes) и только читает
исходники и пакеты Hermes через sys.path; код и окружение Hermes не изменяются.

Мост только смотрит (session.active_list, session.resume) и умеет две команды:
session.interrupt и voice.record. Сессий он не создаёт и текст в разговор не отправляет.
"""
from __future__ import annotations

import asyncio
import logging
import os
import sys
from pathlib import Path
from typing import Callable

log = logging.getLogger(__name__)

POLL_S = 3
BACKOFF = (1, 2, 4, 8, 16, 30)
AMBIENT_PREFIXES = ("voice.", "wake.")     # голосовые события приходят без session_id


def hermes_src() -> Path:
    return Path(os.environ.get("HERMES_DESK_HERMES_SRC")
                or Path(os.environ.get("LOCALAPPDATA", "")) / "hermes" / "hermes-agent")


def _hermes_connect():
    # Клиент Hermes импортируется из его исходников, а его зависимости (ruamel и др.) берутся из
    # venv Hermes, добавленного В КОНЕЦ пути: пакеты самого моста имеют приоритет, Hermes не трогаем.
    src = hermes_src()
    for entry, front in ((str(src), True), (str(src / "venv" / "Lib" / "site-packages"), False)):
        if entry not in sys.path:
            sys.path.insert(0, entry) if front else sys.path.append(entry)
    from hermes_cli.gateway_client import connect_gateway
    return connect_gateway()


def choose_session(sessions: list[dict]) -> str | None:
    """Сессия, за которой следить: идущая сейчас, иначе с самой свежей активностью; не api_server."""
    mine = [s for s in sessions if isinstance(s, dict) and s.get("id") and s.get("source") != "api_server"]
    if not mine:
        return None
    best = max(mine, key=lambda s: (s.get("status") == "running", _activity(s)))
    return best["id"]


def _activity(session: dict) -> float:
    value = session.get("last_active")
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0.0


def _generation(frame) -> int | None:
    value = frame.get("execution_generation") if isinstance(frame, dict) else None
    return value if isinstance(value, int) and not isinstance(value, bool) else None


class Gateway:
    def __init__(self, on_event: Callable[[str, dict], None], on_status: Callable[[bool], None],
                 on_session: Callable[[str], None] | None = None,
                 connect: Callable[[], object] = _hermes_connect, sleep=asyncio.sleep):
        self.on_event = on_event
        self.on_status = on_status
        self.on_session = on_session or (lambda sid: None)
        self._connect = connect
        self._sleep = sleep
        self._client = None
        self._status: bool | None = None
        self._last_session: str | None = None
        self.session_id: str | None = None
        self.generation: int | None = None       # execution_generation сессии: без него шлюз отвечает stale_generation

    # --- управление ------------------------------------------------------------
    async def interrupt(self) -> bool:
        extra = {} if self.generation is None else {"execution_generation": self.generation}
        return await self._control("session.interrupt", **extra)

    async def record(self) -> bool:
        return await self._control("voice.record", action="start")

    async def _control(self, method: str, **params) -> bool:
        client, sid = self._client, self.session_id
        if client is None or sid is None:
            return False
        try:
            await client.rpc(method, session_id=sid, **params)
            return True
        except Exception as exc:  # noqa: BLE001 - отказ шлюза не должен ронять мост
            log.warning("%s refused: %s (code %s)", method, exc, getattr(exc, "code", None))
            return False

    # --- основной цикл ---------------------------------------------------------
    async def run(self) -> None:
        attempt = 0
        while True:
            try:
                async with self._connect() as client:
                    self._client, self.session_id, self.generation = client, None, None
                    await self._poll(client)          # соединение считается здоровым после первого удачного обмена
                    attempt = 0
                    self._set_status(True)
                    await self._serve(client)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - любая ошибка связи ведёт к переподключению
                log.info("gateway connection lost: %s", exc)
            finally:
                self._client = None
            self._set_status(False)
            await self._sleep(BACKOFF[min(attempt, len(BACKOFF) - 1)])
            attempt += 1

    def _set_status(self, ok: bool) -> None:
        if ok != self._status:
            self._status = ok
            self.on_status(ok)

    async def _serve(self, client) -> None:
        tasks =[asyncio.create_task(self._pump(client)), asyncio.create_task(self._poll_forever(client))]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _poll_forever(self, client) -> None:
        while True:
            await self._sleep(POLL_S)
            await self._poll(client)

    async def _poll(self, client) -> None:
        listing = await client.rpc("session.active_list")
        target = choose_session(listing.get("sessions") or [])
        if target is None or target == self.session_id:
            return
        reattach = target == self._last_session           # вернулись к той же сессии после обрыва
        result = await client.rpc("session.resume", session_id=target)
        self.session_id = self._last_session = target
        self.generation = _generation(result)
        log.info("attached to session %s", target)
        self.on_session(target)
        running = bool(isinstance(result, dict) and result.get("running"))
        if running or reattach:                           # пока связи не было, ход мог начаться или кончиться
            self.on_event("bridge.sync", {"running": running})

    async def _pump(self, client) -> None:
        while True:
            frame = await client.events.get()
            if isinstance(frame, BaseException):
                raise ConnectionError(str(frame))
            if not isinstance(frame, dict) or frame.get("method") != "event":
                continue
            params = frame.get("params")
            if not isinstance(params, dict) or not isinstance(params.get("type"), str):
                continue
            kind, sid = params["type"], params.get("session_id")
            if sid == self.session_id and _generation(params) is not None:
                self.generation = _generation(params)
            payload = params.get("payload") if isinstance(params.get("payload"), dict) else {}
            if sid == self.session_id or (not sid and kind.startswith(AMBIENT_PREFIXES)):
                try:
                    self.on_event(kind, payload)
                except Exception:  # noqa: BLE001
                    log.exception("event handler failed for %s", kind)
