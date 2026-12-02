"""Эмулятор экрана девайса: раскладка 320x240 как чистая функция и окно tkinter.

layout() - справочная раскладка для прошивки (firmware/main/ui.c повторяет её координаты).
"""
from __future__ import annotations

import json
import textwrap
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterator

from .reducer import Reducer
from .snapshot import Snapshot

W, H = 320, 240
BG, GREEN, DIM, LIGHT, AMBER, RED = "#07120d", "#5dffa0", "#3aa56a", "#d8ffe8", "#ffc45d", "#ff6b5d"
TRACK = "#143024"
PAD = 10
CHAR = 0.6                      # ширина знака моноширинного шрифта в долях кегля
HOLD_S = 0.8
WARN_PCT = 80
ASK_TEXT_PX, ASK_DETAIL_PX = 20, 16
ASK_BTN_Y, ASK_BTN_H, ASK_BTN_GAP = 186, 46, 8
# Надписи экрана по языку снимка (как firmware/main/hd_strings.c).
LABELS = {
    "ru": {"approval": "РАЗРЕШИТЬ?", "clarify": "ВОПРОС",
           "idle": "ГОТОВ", "listening": "СЛУШАЮ", "working": "РАБОТАЮ", "speaking": "ГОВОРЮ",
           "stopped": "ОСТАНОВЛЕН", "error": "НЕТ СВЯЗИ",
           "ctx": "контекст {pct}% · {used}/{max}", "no_ctx": "контекст —", "task": "Задание: ",
           "step": "шаг {step} · {t}", "steps": "{step} шагов · {t}", "stop": "«Гермес, стоп»",
           "brand": "ГЕРМЕС", "wake": "скажи «Эй, Гермес»", "last": "последнее: ",
           "big_stopped": "ПРЕРВАНО", "no_hermes": "HERMES НЕ ОТВЕЧАЕТ"},
    "en": {"approval": "ALLOW?", "clarify": "QUESTION",
           "idle": "READY", "listening": "LISTENING", "working": "WORKING", "speaking": "SPEAKING",
           "stopped": "STOPPED", "error": "NO LINK",
           "ctx": "context {pct}% · {used}/{max}", "no_ctx": "context —", "task": "Task: ",
           "step": "step {step} · {t}", "steps": "{step} steps · {t}", "stop": '"Hermes, stop"',
           "brand": "HERMES", "wake": 'say "Hey Hermes"', "last": "last: ",
           "big_stopped": "INTERRUPTED", "no_hermes": "HERMES NOT RESPONDING"},
}
ASK_HEAD = {k: LABELS["ru"][k] for k in ("approval", "clarify")}
TITLES = {k: LABELS["ru"][k] for k in ("idle", "listening", "working", "speaking", "stopped", "error")}


def _l(s: Snapshot) -> dict:
    return LABELS.get(s.lang, LABELS["ru"])
ICONS = {"idle": "dot", "listening": "ring", "working": "play", "speaking": "note", "stopped": "square",
         "error": "square"}


@dataclass(frozen=True)
class DrawOp:
    kind: str                   # text | rect | icon
    x: float
    y: float
    w: float
    h: float
    color: str
    text: str = ""
    tag: str = ""
    size: int = 12
    bold: bool = False


def _text(x, y, text, color, size=12, bold=False, tag="", right=False, center=False) -> DrawOp:
    width = len(text) * size * CHAR
    if right:
        x = x - width
    if center:
        x = (W - width) / 2
    return DrawOp("text", x, y, width, size + 2, color, text, tag, size, bold)


def _k(n: int) -> str:
    return f"{round(n / 1000)}k"


def _mmss(seconds: int) -> str:
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


def _wrap(text: str, size: int, lines: int) -> list[str]:
    """Перенос по ширине экрана; не влезшее обрезается многоточием на последней строке."""
    width = int((W - 2 * PAD) / (size * CHAR))
    out = textwrap.wrap(text, width) or []
    if len(out) > lines:
        out = out[:lines]
        out[-1] = out[-1][: width - 1] + "…"
    return out


def ask_buttons(s: Snapshot) -> list[tuple[str, float, float, float, float]]:
    """Кнопки карточки (key, x, y, w, h): во всю ширину снизу, поровну."""
    if s.ask is None or not s.ask.choices:
        return []
    n = len(s.ask.choices)
    w = (W - 2 * PAD - ASK_BTN_GAP * (n - 1)) / n
    return [(c.key, PAD + i * (w + ASK_BTN_GAP), ASK_BTN_Y, w, ASK_BTN_H) for i, c in enumerate(s.ask.choices)]


def hit_button(s: Snapshot, x: float, y: float) -> str | None:
    for key, bx, by, bw, bh in ask_buttons(s):
        if bx <= x <= bx + bw and by <= y <= by + bh:
            return key
    return None


def _ask_layout(s: Snapshot) -> list[DrawOp]:
    """Карточка запроса поверх любой темы: заголовок и сессия, текст 20 px, деталь 16 px, кнопки снизу."""
    a = s.ask
    ops = [DrawOp("rect", 0, 0, W, H, BG, tag="ask_bg"),
           _text(PAD, 8, _l(s).get(a.kind, _l(s)["clarify"]), AMBER, 13, True, "ask_head")]
    if s.title:
        ops.append(_text(W - PAD, 9, s.title[:20], DIM, 12, tag="ask_sess", right=True))
    y = 34
    for line in _wrap(a.text, ASK_TEXT_PX, 3):
        ops.append(_text(PAD, y, line, LIGHT, ASK_TEXT_PX, tag="ask_text"))
        y += ASK_TEXT_PX + 4
    y += 6
    for line in _wrap(a.detail, ASK_DETAIL_PX, max(0, min(4, (ASK_BTN_Y - 6 - y) // (ASK_DETAIL_PX + 3)))):
        ops.append(_text(PAD, y, line, DIM, ASK_DETAIL_PX, tag="ask_detail"))
        y += ASK_DETAIL_PX + 3
    for (key, bx, by, bw, bh), choice in zip(ask_buttons(s), a.choices):
        color = RED if key == "deny" else GREEN
        ops.append(DrawOp("rect", bx, by, bw, bh, color, tag="ask_btn:" + key))
        size = 16 if len(choice.label) * 16 * CHAR <= bw - 8 else 12
        label = choice.label[: int((bw - 8) / (size * CHAR))]
        ops.append(DrawOp("text", bx + (bw - len(label) * size * CHAR) / 2, by + (bh - size) / 2,
                          len(label) * size * CHAR, size + 2, BG, label, "ask_label", size, True))
    return ops


def layout(s: Snapshot) -> list[DrawOp]:
    if s.ask is not None and s.state != "error":
        return _ask_layout(s)
    warn = s.ctx is not None and s.ctx.pct >= WARN_PCT
    main = AMBER if warn else GREEN
    dim = "#a8803a" if warn else DIM
    title_color = RED if s.state in ("stopped", "error") else main
    ops: list[DrawOp] = [DrawOp("rect", 0, 0, W, H, BG, tag="bg")]

    # верхняя строка: состояние и контекст
    ops.append(DrawOp("icon", PAD, 10, 10, 10, title_color, ICONS[s.state], "state_icon"))
    L = _l(s)
    ops.append(_text(PAD + 15, 8, L[s.state], title_color, 13, True, "title"))
    if s.ctx is None:
        ctx_text = L["no_ctx"]
    else:
        ctx_text = L["ctx"].format(pct=s.ctx.pct, used=_k(s.ctx.used), max=_k(s.ctx.max))
    ops.append(_text(W - PAD, 9, ctx_text, main if warn else DIM, 12, tag="ctx", right=True))
    track_w = W - 2 * PAD
    ops.append(DrawOp("rect", PAD, 30, track_w, 6, TRACK, tag="bar_track"))
    fill = round(track_w * s.ctx.pct / 100) if s.ctx else 0
    ops.append(DrawOp("rect", PAD, 30, fill, 6, main, tag="bar_fill"))

    if s.state in ("working", "speaking") and s.task:
        ops.append(_text(PAD, 45, L["task"] + s.task, "#ffe9c2" if warn else LIGHT, 12, tag="task"))

    if s.state == "working":
        for i, item in enumerate(s.feed[-5:]):
            y = 66 + i * 19
            running = item.s == "run"
            color = main if running else (RED if item.s == "err" else dim)
            ops.append(DrawOp("icon", PAD, y + 3, 9, 9, color, {"run": "play", "err": "cross"}.get(item.s, "check"),
                              "feed_icon"))
            ops.append(_text(PAD + 14, y, f"{item.tool:<10} {item.text}".rstrip(), color, 12, running, "feed"))
        ops.append(_text(PAD, 222, L["step"].format(step=s.step, t=_mmss(s.elapsed)), dim, 11, tag="foot"))
        ops.append(_text(W - PAD, 222, L["stop"], dim, 11, tag="foot_r", right=True))
    elif s.state == "speaking":
        for i, line in enumerate(textwrap.wrap(s.text, 40)[:8]):
            ops.append(_text(PAD, 66 + i * 18, line, LIGHT, 12, tag="answer"))
        ops.append(_text(PAD, 222, L["steps"].format(step=s.step, t=_mmss(s.elapsed)), dim, 11, tag="foot"))
        ops.append(_text(W - PAD, 222, L["stop"], dim, 11, tag="foot_r", right=True))
    elif s.state == "listening":
        for i, height in enumerate((14, 34, 48, 26, 40, 18, 30, 10)):
            ops.append(DrawOp("rect", 114 + i * 12, 92 - height / 2, 7, height, main, tag="wave"))
        for i, line in enumerate(textwrap.wrap(s.text, 40)[:5]):
            ops.append(_text(0, 128 + i * 18, line, LIGHT, 12, tag="heard", center=True))
    elif s.state == "idle":
        ops.append(_text(0, 78, L["brand"], main, 24, tag="big", center=True))
        ops.append(_text(0, 116, L["wake"], dim, 12, tag="sub", center=True))
        if s.last:
            ops.append(_text(PAD, 222, L["last"] + s.last, dim, 11, tag="foot"))
    elif s.state == "stopped":
        ops.append(_text(0, 80, L["big_stopped"], RED, 20, tag="big", center=True))
        ops.append(_text(0, 114, s.last, dim, 12, tag="sub", center=True))
    else:   # error
        ops.append(_text(0, 80, L["no_hermes"], RED, 18, tag="big", center=True))
        ops.append(_text(0, 114, s.last, dim, 12, tag="sub", center=True))
    return ops


def replay(path: str | Path) -> Iterator[tuple[float, Snapshot]]:
    """Проиграть записанную трассу: (пауза перед шагом в секундах, снимок после него)."""
    reducer, previous = Reducer(), None
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            reducer.apply(row["event"], row["payload"], row["t"])
            yield (0.0 if previous is None else max(0.0, row["t"] - previous)), reducer.snapshot(row["t"])
            previous = row["t"]


def run_window(get_snapshot: Callable[[], Snapshot], on_event: Callable[[dict], None], scale: int = 2,
               tick: Callable[[], None] | None = None) -> None:
    """Окно-эмулятор: клик = tap (по кнопке карточки - choose), удержание от 0,8 с = hold.
    tick вызывается ~20 раз в секунду."""
    import tkinter as tk

    root = tk.Tk()
    root.title("Hermes Desk — симулятор")
    root.resizable(False, False)
    canvas = tk.Canvas(root, width=W * scale, height=H * scale, bg=BG, highlightthickness=0)
    canvas.pack()
    pressed = {"at": None, "held": False}

    def press(_):
        pressed.update(at=time.monotonic(), held=False)

    def release(event):
        if pressed["at"] is not None and not pressed["held"]:
            snap = get_snapshot()
            if snap.ask is not None:                     # на карточке тап - только по кнопке
                key = hit_button(snap, event.x / scale, event.y / scale)
                if key is not None:
                    on_event({"v": 1, "ev": "choose", "id": snap.ask.id, "choice": key})
            else:
                on_event({"v": 1, "ev": "tap"})
        pressed["at"] = None

    def draw_icon(op: DrawOp):
        x0, y0, x1, y1 = op.x * scale, op.y * scale, (op.x + op.w) * scale, (op.y + op.h) * scale
        if op.text in ("dot", "ring", "note"):
            canvas.create_oval(x0, y0, x1, y1, fill=op.color if op.text != "ring" else "", outline=op.color, width=2)
        elif op.text == "play":
            canvas.create_polygon(x0, y0, x1, (y0 + y1) / 2, x0, y1, fill=op.color)
        elif op.text == "square":
            canvas.create_rectangle(x0, y0, x1, y1, fill=op.color, outline="")
        elif op.text == "check":
            canvas.create_line(x0, (y0 + y1) / 2, (x0 + x1) / 2, y1, x1, y0, fill=op.color, width=2)
        else:
            canvas.create_line(x0, y0, x1, y1, fill=op.color, width=2)
            canvas.create_line(x0, y1, x1, y0, fill=op.color, width=2)

    def frame():
        if tick:
            tick()
        if pressed["at"] is not None and not pressed["held"] and time.monotonic() - pressed["at"] >= HOLD_S:
            pressed["held"] = True
            on_event({"v": 1, "ev": "hold"})
        canvas.delete("all")
        for op in layout(get_snapshot()):
            if op.kind == "rect":
                canvas.create_rectangle(op.x * scale, op.y * scale, (op.x + op.w) * scale, (op.y + op.h) * scale,
                                        fill=op.color, outline="")
            elif op.kind == "text":
                canvas.create_text(op.x * scale, op.y * scale, text=op.text, fill=op.color, anchor="nw",
                                   font=("Consolas", -op.size * scale, "bold" if op.bold else "normal"))
            else:
                draw_icon(op)
        root.after(50, frame)

    canvas.bind("<ButtonPress-1>", press)
    canvas.bind("<ButtonRelease-1>", release)
    frame()
    root.mainloop()
