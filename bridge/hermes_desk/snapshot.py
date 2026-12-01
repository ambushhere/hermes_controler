"""Снимок экрана Hermes Desk: то, что мост шлёт девайсу одной строкой JSON.

Контракт — protocol/PROTOCOL.md. Здесь же вся очистка и обрезка текста:
прошивка получает строки, которые уже помещаются на экран и в её шрифт.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

STATES = ("idle", "listening", "working", "speaking", "stopped", "error")
FEED_STATUSES = ("ok", "err", "run")

TASK_MAX = 31
TITLE_MAX = 32
TOOL_MAX = 16                  # действие человеческим языком: «Правлю файл»
FEED_TEXT_MAX = 28
SESS_MAX = 4
SESS_TITLE_MAX = 20
SESS_ACT_MAX = 16
THEMES = ("orb", "list")       # «Орб» и «Диспетчер»; прошивка 0.4.0+, старые поле пропускают
TEXT_MAX = 240
LAST_MAX = 30
FEED_MAX = 5
LINE_MAX = 3072

_EXTRA = "«»…—№"
_SPACE = re.compile(r"\s+")


def _allowed(ch: str) -> bool:
    code = ord(ch)
    return 0x20 <= code <= 0x7E or 0x400 <= code <= 0x45F or ch in _EXTRA


def clean(text, limit: int) -> str:
    """Одна строка не длиннее limit из символов, которые есть в шрифте девайса."""
    if text is None:
        return ""
    text = _SPACE.sub(" ", str(text)).strip()
    text = "".join(ch if _allowed(ch) else "?" for ch in text)
    if len(text) > limit:
        text = text[: limit - 1] + "…"
    return text


@dataclass
class FeedItem:
    s: str
    tool: str
    text: str


@dataclass
class Ctx:
    used: int
    max: int
    pct: int


@dataclass
class SessionRow:
    """Строка списка сессий: название, состояние, текущее действие, номер шага, выбрана ли (её показывает экран)."""
    title: str
    state: str = "idle"
    act: str = ""
    step: int = 0
    sel: bool = False


@dataclass
class Snapshot:
    state: str = "idle"
    ctx: Ctx | None = None
    task: str = ""
    feed: list[FeedItem] = field(default_factory=list)
    step: int = 0
    elapsed: int = 0
    text: str = ""
    last: str = ""
    title: str = ""
    sess: list[SessionRow] = field(default_factory=list)
    theme: str = "orb"

    def to_dict(self) -> dict:
        if self.state not in STATES:
            raise ValueError(f"unknown state: {self.state!r}")
        ctx = None
        if self.ctx is not None:
            ctx = {"used": max(0, int(self.ctx.used)), "max": max(0, int(self.ctx.max)),
                   "pct": min(100, max(0, int(self.ctx.pct)))}
        return {
            "v": 1,
            "state": self.state,
            "ctx": ctx,
            "task": clean(self.task, TASK_MAX),
            "feed": [{"s": item.s if item.s in FEED_STATUSES else "ok",
                      "tool": clean(item.tool, TOOL_MAX),
                      "text": clean(item.text, FEED_TEXT_MAX)} for item in self.feed[-FEED_MAX:]],
            "step": max(0, int(self.step)),
            "elapsed": max(0, int(self.elapsed)),
            "text": clean(self.text, TEXT_MAX),
            "last": clean(self.last, LAST_MAX),
            "title": clean(self.title, TITLE_MAX),
            "sess": [{"t": clean(row.title, SESS_TITLE_MAX), "s": row.state if row.state in STATES else "idle",
                      "a": clean(row.act, SESS_ACT_MAX), "n": max(0, int(row.step)), "sel": bool(row.sel)}
                     for row in self.sess[:SESS_MAX]],
            "theme": self.theme if self.theme in THEMES else THEMES[0],
        }

    def to_line(self) -> bytes:
        line = json.dumps(self.to_dict(), ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n"
        assert len(line) <= LINE_MAX, "limits above keep every snapshot under LINE_MAX"
        return line


def from_dict(data: dict) -> Snapshot:
    ctx = data.get("ctx")
    return Snapshot(
        state=data.get("state", "idle"),
        ctx=Ctx(ctx["used"], ctx["max"], ctx["pct"]) if ctx else None,
        task=data.get("task", ""),
        feed=[FeedItem(f.get("s", "ok"), f.get("tool", ""), f.get("text", "")) for f in data.get("feed", [])],
        step=data.get("step", 0),
        elapsed=data.get("elapsed", 0),
        text=data.get("text", ""),
        last=data.get("last", ""),
        title=data.get("title", ""),
        sess=[SessionRow(r.get("t", ""), r.get("s", "idle"), r.get("a", ""), r.get("n", 0), bool(r.get("sel")))
              for r in data.get("sess", []) if isinstance(r, dict)],
        theme=data.get("theme", "orb"),
    )
