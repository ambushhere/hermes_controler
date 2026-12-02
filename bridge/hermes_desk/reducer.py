"""Свёртка событий шлюза Hermes в состояние экрана.

Имена событий и поля - из tui_gateway/contracts/events.py Hermes v0.23.
Reducer ничего не знает о сети и времени: время передаётся снаружи.
"""
from __future__ import annotations

import json
from dataclasses import replace

from .humanize import action, detail
from .i18n import tr
from .snapshot import Ctx, FeedItem, Snapshot

STOPPED_HOLD_S = 5.0
SPEAK_TAIL_S = 1.0
FEED_KEEP = 5


def _int(value) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value)


def _failed(result) -> bool:
    if isinstance(result, str):
        try:
            result = json.loads(result)
        except ValueError:
            return False
    if not isinstance(result, dict):
        return False
    return bool(result.get("error")) or (_int(result.get("exit_code")) or 0) != 0


def _tool_text(payload: dict) -> str:
    for key in ("preview", "args_text"):
        if isinstance(payload.get(key), str) and payload[key].strip():
            return payload[key]
    args = payload.get("args")
    if isinstance(args, dict):
        for value in args.values():
            if isinstance(value, (str, int, float)) and str(value).strip():
                return str(value)
    return ""


class Reducer:
    def __init__(self, lang: str = "ru") -> None:
        self.lang = lang                              # язык строк, которые пишет сам мост (i18n.py)
        self._gateway_ok = True
        self.reset()

    def reset(self) -> None:
        """Забыть всё о разговоре (мост переключился на другую сессию)."""
        self._state = "idle"
        self._ctx: Ctx | None = None
        self._task = ""
        self._pending_task = ""
        self._feed: list[FeedItem] = []
        self._tool_ids: list[str] = []
        self._step = 0
        self._started_at: float | None = None
        self._ended_at: float | None = None
        self._stopped_at: float | None = None
        self._text = ""
        self._last = ""
        self._spk = False
        self._spk_off_at: float | None = None

    # --- входы -----------------------------------------------------------------
    def set_task(self, text: str) -> None:
        self._pending_task = text or ""
        if self._state == "working":
            self._task = self._pending_task

    def set_gateway_ok(self, ok: bool) -> None:
        self._gateway_ok = bool(ok)

    def set_audio(self, mic: bool, spk: bool, now: float) -> None:
        if self._spk and not spk:
            self._spk_off_at = now
        if spk:
            self._spk_off_at = None
        self._spk = bool(spk)

    def apply(self, event: str, payload, now: float) -> None:
        if not isinstance(payload, dict):
            return
        handler = getattr(self, "_on_" + event.replace(".", "_"), None) if isinstance(event, str) else None
        if handler is not None:
            handler(payload, now)

    # --- события шлюза ---------------------------------------------------------
    def _on_message_start(self, p: dict, now: float) -> None:
        self._state = "working"
        self._feed, self._tool_ids, self._step = [], [], 0
        self._started_at, self._ended_at, self._stopped_at = now, None, None
        self._text = ""
        self._task = self._pending_task or (p.get("display_text") if isinstance(p.get("display_text"), str) else "") or ""
        self._pending_task = ""

    def _on_tool_start(self, p: dict, now: float) -> None:
        if self._state != "working":
            self._on_message_start({}, now)
        self._step += 1
        self._feed.append(FeedItem("run", action(p.get("name"), p.get("args"), self.lang), detail(p) or _tool_text(p)))
        self._tool_ids.append(str(p.get("tool_id") or ""))
        if len(self._feed) > FEED_KEEP:
            self._feed, self._tool_ids = self._feed[-FEED_KEEP:], self._tool_ids[-FEED_KEEP:]

    def _on_tool_complete(self, p: dict, now: float) -> None:
        tool_id = str(p.get("tool_id") or "")
        if tool_id and tool_id in self._tool_ids:
            index = len(self._tool_ids) - 1 - self._tool_ids[::-1].index(tool_id)
            failed = p.get("is_error") is True or _failed(p.get("result"))
            self._feed[index] = replace(self._feed[index], s="err" if failed else "ok")

    def _on_bridge_sync(self, p: dict, now: float) -> None:
        """Мост подключился к сессии: шлюз сообщает, идёт ли в ней ход (ход мог кончиться без нас)."""
        if p.get("running"):
            if self._state != "working":
                self._on_message_start({}, now)
        elif self._state == "working":
            self._feed = [replace(f, s="ok") if f.s == "run" else f for f in self._feed]
            self._ended_at, self._state, self._last = now, "idle", tr(self.lang, "turn_done")

    def _on_session_usage(self, p: dict, now: float) -> None:
        self._set_usage(p.get("usage"))

    def _on_message_complete(self, p: dict, now: float) -> None:
        self._set_usage(p.get("usage"))
        self._ended_at = now
        self._feed = [replace(f, s="ok") if f.s == "run" else f for f in self._feed]
        text = p.get("text") if isinstance(p.get("text"), str) else ""
        status = p.get("status")
        if status == "interrupted":
            self._state, self._stopped_at = "stopped", now
            tool = self._feed[-1].tool if self._feed else ""
            self._last = tr(self.lang, "stopped_at", step=self._step, tool=tool) if tool else tr(self.lang, "interrupted")
            return
        self._state = "idle"
        if status == "error":
            self._last = tr(self.lang, "error_prefix") + str(p.get("error") or p.get("failure_reason") or "")
        else:
            self._text = text
            self._last = text

    def _on_wake_detected(self, p: dict, now: float) -> None:
        self._listen()

    def _on_voice_status(self, p: dict, now: float) -> None:
        if p.get("state") == "idle":
            if self._state == "listening":
                self._state = "idle"
        else:
            self._listen()

    def _on_voice_partial(self, p: dict, now: float) -> None:
        if isinstance(p.get("text"), str):
            self._listen()
            self._text = p["text"]

    def _on_voice_transcript(self, p: dict, now: float) -> None:
        if isinstance(p.get("text"), str) and p["text"].strip() and not p.get("stop_phrase"):
            self.set_task(p["text"])
            self._text = p["text"]

    # --- внутреннее ------------------------------------------------------------
    def _listen(self) -> None:
        if self._state in ("idle", "stopped", "listening"):
            if self._state != "listening":
                self._text = ""
            self._state = "listening"

    def _set_usage(self, usage) -> None:
        if not isinstance(usage, dict) or ("context_used" not in usage and "context_max" not in usage):
            return                                    # в этом кадре про контекст ничего нет: оставить прежнее
        used, limit = _int(usage.get("context_used")), _int(usage.get("context_max"))
        if used is None or limit is None or limit <= 0:
            self._ctx = None                          # размер стал неизвестен: не показывать устаревший процент
            return
        pct = _int(usage.get("context_percent"))
        if pct is None:
            pct = round(100 * used / limit)
        self._ctx = Ctx(used, limit, pct)

    def snapshot(self, now: float) -> Snapshot:
        state = self._state
        if state == "stopped" and self._stopped_at is not None and now - self._stopped_at >= STOPPED_HOLD_S:
            state = self._state = "idle"
        if state == "idle":
            speaking = self._spk or (self._spk_off_at is not None and now - self._spk_off_at < SPEAK_TAIL_S)
            if speaking:
                state = "speaking"
        elapsed = 0
        if self._started_at is not None:
            elapsed = int((self._ended_at if self._ended_at is not None else now) - self._started_at)
        last = self._last
        if not self._gateway_ok:
            state, last = "error", tr(self.lang, "no_gateway")
        return Snapshot(state, self._ctx, self._task, list(self._feed), self._step, max(0, elapsed),
                        self._text, last)
