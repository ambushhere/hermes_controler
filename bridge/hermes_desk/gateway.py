"""Клиент шлюза Hermes: зритель активной сессии Hermes Desktop.

Подключение делает собственный клиент Hermes (hermes_cli.gateway_client.connect_gateway):
он получает одноразовый тикет через локальный управляющий сокет и открывает /api/ws.
Мост работает в своём venv (Python той же версии 3.11, что у Hermes) и только читает
исходники и пакеты Hermes через sys.path; код и окружение Hermes не изменяются.

Мост смотрит (session.active_list, session.resume) и умеет команды: session.interrupt,
approval.respond / clarify.respond (ответ с платы на запрос агента),
voice.record (при отказе 4015 сам включает голос через slash.exec "/voice on") и prompt.submit. Сессий он не создаёт. Текст в разговор отправляет только один: то,
что Hermes распознал по voice.record, запрошенному самим мостом (voice.transcript приходит тому,
кто начал запись, а не окну Desktop, поэтому отправить его больше некому).
"""
from __future__ import annotations

import asyncio
import logging
import os
import sys
import uuid
from pathlib import Path
from typing import Callable

log = logging.getLogger(__name__)

POLL_S = 3
WATCH_MAX = 4                              # за сколькими сессиями следить сразу (список на экране)
BACKOFF = (1, 2, 4, 8, 16, 30)
AMBIENT_PREFIXES = ("voice.", "wake.")     # голосовые события приходят без session_id
RECORDING, VOICE_OFF, BUSY, NO_SESSION, FAILED = "recording", "voice_off", "busy", "no_session", "failed"
RESOLVED, GONE = "resolved", "gone"        # ответ на запрос принят / запроса уже нет (ответили в Desktop, таймаут)
RETRY_REASONS = ("stale_generation", "permission_denied")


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


# Статусы session.active_list (gateway/session_active_list.py): waiting - ход идёт, но ждёт человека
# (подтверждение, уточнение); working/running - ход идёт; starting - ход принят, агент ещё не начал.
RANK = {"waiting": 2, "working": 1, "running": 1, "starting": 1}
BUSY_STATUSES = tuple(RANK)


def _rank(session: dict) -> int:
    return RANK.get(session.get("status"), 0)


def _busy(session: dict) -> bool:
    return _rank(session) > 0


def visible_sessions(sessions: list[dict], limit: int = WATCH_MAX) -> list[dict]:
    """Сессии для экрана: свои (не api_server), сначала ждущие человека, затем идущие, затем по свежести."""
    mine = [s for s in sessions if isinstance(s, dict) and s.get("id") and s.get("source") != "api_server"]
    return sorted(mine, key=lambda s: (_rank(s), _activity(s)), reverse=True)[:limit]


def choose_session(sessions: list[dict], current: str | None = None) -> str | None:
    """Сессия в фокусе (её подробности на экране, в неё идёт голос): ждущая человека, иначе идущая, иначе
    самая свежая. Идущий фокус держится, пока он не хуже лучшей по статусу: last_active - это конец
    последнего хода, а не живая активность, и без этого две идущие сессии перебивали бы друг друга.
    Среди простаивающих выигрывает самая свежая (только что закончившая ход)."""
    rows = visible_sessions(sessions)
    if not rows:
        return None
    best = rows[0]
    held = next((s for s in rows if s["id"] == current), None) if current else None
    if held is not None and _rank(held) > 0 and _rank(held) >= _rank(best):
        return current
    return best["id"]


def _activity(session: dict) -> float:
    value = session.get("last_active")
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0.0


def first_prompt(result) -> str:
    """Первая фраза пользователя из истории session.resume: подпись для сессии без названия."""
    messages = result.get("messages") if isinstance(result, dict) else None
    for message in messages or []:
        if isinstance(message, dict) and message.get("role") == "user" and isinstance(message.get("content"), str):
            if message["content"].strip():
                return message["content"].strip()
    return ""


def open_prompts(result) -> list[dict]:
    """Открытые запросы сессии из session.resume (поле prompts): после переподключения карточка возвращается."""
    prompts = result.get("prompts") if isinstance(result, dict) else None
    return [p for p in prompts or [] if isinstance(p, dict) and p.get("kind") in ("approval", "clarify")
            and isinstance(p.get("prompt_id"), str)]


def _generation(frame) -> int | None:
    value = frame.get("execution_generation") if isinstance(frame, dict) else None
    return value if isinstance(value, int) and not isinstance(value, bool) else None


class Gateway:
    def __init__(self, on_event: Callable[[str, dict], None], on_status: Callable[[bool], None],
                 on_session: Callable[[str], None] | None = None,
                 connect: Callable[[], object] = _hermes_connect, sleep=asyncio.sleep,
                 on_listing: Callable[[list[dict]], None] | None = None,
                 on_other: Callable[[str, str, dict], None] | None = None):
        self.on_event = on_event
        self.on_listing = on_listing or (lambda rows: None)     # список сессий для экрана, на каждом опросе
        self.on_other = on_other                                # события остальных видимых сессий: (sid, kind, payload)
        self._watched: set[str] = set()                         # сессии, на которые подписано текущее соединение
        self.prompts: dict[str, str] = {}                       # первая фраза пользователя по сессиям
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

    async def record(self) -> str:
        """Начать запись голоса в Hermes. RECORDING или причина отказа (VOICE_OFF, BUSY, NO_SESSION, FAILED)."""
        if self._client is None or self.session_id is None:
            return NO_SESSION
        status = await self._record_once()
        if status == VOICE_OFF and await self._voice_on():   # голос в сессии выключен: включить, как /voice on
            status = await self._record_once()
        return status

    async def _voice_on(self) -> bool:
        """Включить голосовой режим сессии той же командой, что набирает пользователь (`/voice on`)."""
        try:
            await self._client.rpc("slash.exec", session_id=self.session_id, command="/voice on")
            log.info("voice mode enabled in %s", self.session_id)
            return True
        except Exception as exc:  # noqa: BLE001
            log.warning("/voice on refused: %s (code %s)", exc, getattr(exc, "code", None))
            return False

    async def _record_once(self) -> str:
        try:
            result = await self._client.rpc("voice.record", session_id=self.session_id, action="start")
        except Exception as exc:  # noqa: BLE001 - отказ шлюза не должен ронять мост
            code = getattr(exc, "code", None)
            log.warning("voice.record refused: %s (code %s)", exc, code)
            return VOICE_OFF if code == 4015 else FAILED
        status = result.get("status") if isinstance(result, dict) else None
        if status == "busy":                              # микрофон держит ухо Hermes или другая запись
            log.warning("voice.record busy: %s", result)
            return BUSY
        return RECORDING

    async def submit(self, text: str) -> bool:
        """Отправить распознанную фразу в сессию как голосовой ход (так же делает Hermes Desktop).

        Владелец сессии принимает ход только с `submission_id` (уникальный id заявки, по нему он
        отсеивает повторы), иначе отвечает 4001 invalid_params. Если соединение не подписано на
        сессию (permission_denied - например, переподключились), мост подписывается заново и
        повторяет заявку с тем же id."""
        client, sid = self._client, self.session_id
        if client is None or sid is None:
            return False
        params = {"text": text, "voice_turn": True, "submission_id": "hermes-desk-" + uuid.uuid4().hex}
        for attempt in range(2):
            try:
                await client.rpc("prompt.submit", session_id=sid, **params)
                return True
            except Exception as exc:  # noqa: BLE001 - отказ шлюза не должен ронять мост
                reason = str(exc)
                log.warning("prompt.submit refused: %s (code %s)", reason, getattr(exc, "code", None))
                if attempt or "permission_denied" not in reason:
                    return False
                try:
                    await client.rpc("session.resume", session_id=sid)
                    self._watched.add(sid)
                except Exception as again:  # noqa: BLE001
                    log.warning("session.resume before retry failed: %s", again)
                    return False
        return False

    async def respond(self, session_id: str, prompt_id: str, generation: int | None, kind: str, value: str) -> str:
        """Ответить на запрос агента: approval.respond (choice) или clarify.respond (answer).

        Набор ключей шлюз проверяет точно: {session_id, execution_generation, prompt_id, choice|answer}.
        RESOLVED - принято; GONE - запроса уже нет; FAILED - отказ, карточку оставить. Если шлюз
        отвечает stale_generation или permission_denied, мост подписывается заново (session.resume),
        и если запрос ещё открыт, повторяет ответ с его текущим execution_generation."""
        client = self._client
        if client is None:
            return FAILED
        method, field = ("clarify.respond", "answer") if kind == "clarify" else ("approval.respond", "choice")
        for attempt in range(2):
            try:
                result = await client.rpc(method, session_id=session_id, execution_generation=generation,
                                          prompt_id=prompt_id, **{field: value})
                status = result.get("status") if isinstance(result, dict) else None
                log.info("%s %s -> %s", method, prompt_id, status)
                return RESOLVED if status == "resolved" else GONE
            except Exception as exc:  # noqa: BLE001 - отказ шлюза не должен ронять мост
                reason = str(exc)
                log.warning("%s refused: %s (code %s)", method, reason, getattr(exc, "code", None))
                if attempt or not any(r in reason for r in RETRY_REASONS):
                    return FAILED
                try:
                    resumed = await client.rpc("session.resume", session_id=session_id)
                    self._watched.add(session_id)
                except Exception as again:  # noqa: BLE001
                    log.warning("session.resume before respond retry failed: %s", again)
                    return FAILED
                prompt = next((p for p in open_prompts(resumed) if p["prompt_id"] == prompt_id), None)
                if prompt is None:
                    return GONE
                generation = _generation(prompt)
        return FAILED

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
                    self._watched = set()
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
        sessions = listing.get("sessions") or []
        rows = visible_sessions(sessions)
        self.on_listing(rows)
        target = choose_session(sessions, self.session_id)
        if target is not None and target != self.session_id:
            reattach = target == self._last_session           # вернулись к той же сессии после обрыва
            result = await client.rpc("session.resume", session_id=target)
            self._remember(target, result)
            self.session_id = self._last_session = target
            self.generation = _generation(result)
            log.info("attached to session %s", target)
            self.on_session(target)
            running = bool(isinstance(result, dict) and result.get("running"))
            if running or reattach:                           # пока связи не было, ход мог начаться или кончиться
                self.on_event("bridge.sync", {"running": running})
            for prompt in open_prompts(result):               # запросы, открытые до подключения моста
                self.on_event(prompt["kind"] + ".request", prompt)
        if self.on_other is None:
            return
        for row in rows:                                      # подписка на остальные сессии из списка на экране
            sid = row["id"]
            if sid in self._watched:
                continue
            result = await client.rpc("session.resume", session_id=sid)
            self._remember(sid, result)
            self.on_other(sid, "bridge.sync", {"running": bool(isinstance(result, dict) and result.get("running"))})
            for prompt in open_prompts(result):
                self.on_other(sid, prompt["kind"] + ".request", prompt)

    def _remember(self, sid: str, result) -> None:
        self._watched.add(sid)
        if prompt := first_prompt(result):
            self.prompts[sid] = prompt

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
            try:
                if sid == self.session_id or (not sid and kind.startswith(AMBIENT_PREFIXES)):
                    self.on_event(kind, payload)
                elif sid in self._watched and self.on_other is not None:
                    self.on_other(sid, kind, payload)
            except Exception:  # noqa: BLE001
                log.exception("event handler failed for %s", kind)
