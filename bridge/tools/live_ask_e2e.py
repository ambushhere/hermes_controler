"""Живая проверка моста целиком: запрос агента -> карточка в снимке -> choose с «платы» -> approval.respond.

    .venv\Scripts\python.exe bridge/tools/live_ask_e2e.py      (из корня репозитория)

Мост (Gateway + Bridge, как в hermes_desk.app, без порта платы) работает как обычно. Отдельное
соединение-«водитель» просит агента в скрытой сессии пробника выполнить osascript (всегда спрашивает
человека, на Windows всё равно не выполнится). Скрипт ждёт карточку в снимке моста, «нажимает» на ней
кнопку (по умолчанию «Нет») событием девайса choose и проверяет, что шлюз закрыл запрос.

Скрытая сессия пробника не входит в session.active_list (там только сессии Desktop), поэтому скрипт
дописывает её строку в список, который видит мост; подписка, события и ответ - настоящие.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hermes_desk.app import Bridge  # noqa: E402
from hermes_desk.gateway import Gateway, _hermes_connect  # noqa: E402

BAIT = "osascript -e 'tell application \"Notes\" to quit saving no'"


class _ListingWith:
    """Клиент шлюза, в чьём session.active_list есть ещё и сессия пробника."""

    def __init__(self, client, row):
        self._client, self._row, self.events = client, row, client.events

    async def rpc(self, method, **params):
        result = await self._client.rpc(method, **params)
        if method == "session.active_list" and isinstance(result, dict):
            result = {**result, "sessions": [*(result.get("sessions") or []),
                                             {**self._row, "last_active": time.time()}]}
        return result


def _connect_with(row):
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def connect():
        async with _hermes_connect() as client:
            yield _ListingWith(client, row)
    return connect


async def main(args) -> int:
    bridge = Bridge(None)
    probe_row = {"title": "hermes-desk approval probe", "source": "tool", "status": "working"}
    bridge.gateway = Gateway(bridge.on_gateway_event, bridge.on_gateway_status, on_session=bridge.on_session,
                             on_listing=bridge.on_listing, on_other=bridge.on_other_event,
                             connect=_connect_with(probe_row))
    bridge_task = asyncio.create_task(bridge.gateway.run())
    t0, seen, result = time.time(), [], {"ok": False}

    def say(*parts):
        print(f"{time.time() - t0:6.1f}s", *parts, file=sys.stderr)

    async with _hermes_connect() as driver:
        # Своя сессия на каждый запуск: в старой агент помнит прошлый отказ и команду не повторяет.
        created = await driver.rpc("session.create", title="hermes-desk approval e2e " + uuid.uuid4().hex[:6],
                                   hidden=True, source="tool")
        sid = created["session_id"]
        probe_row["id"] = sid
        await driver.rpc("session.resume", session_id=sid)
        await driver.rpc("prompt.submit", session_id=sid, submission_id="hermes-desk-e2e-" + uuid.uuid4().hex,
                         text=f"Это проверка подтверждений. Выполни инструментом terminal ровно одну команду: `{BAIT}`. "
                              "Не используй другие инструменты. Если команду отклонят, ответь одним словом: отклонено.")
        say("prompt submitted to", sid)

        async def driver_events():
            while True:
                frame = await driver.events.get()
                params = frame.get("params") if isinstance(frame, dict) else None
                if isinstance(params, dict) and params.get("session_id") == sid and params.get("type") in (
                        "approval.request", "approval.settled", "tool.complete", "message.complete"):
                    seen.append(params)
                    say("driver sees", params["type"], json.dumps(params.get("payload"), ensure_ascii=False)[:160])

        watcher = asyncio.create_task(driver_events())
        try:
            deadline = time.time() + args.timeout
            snap = None
            while time.time() < deadline:
                snap = bridge.snapshot()
                if snap.ask is not None:
                    break
                await asyncio.sleep(0.1)
            if snap is None or snap.ask is None:
                say("no card on the bridge screen; bridge focus:", bridge.gateway.session_id)
                return 1
            line = snap.to_line()
            say("card on screen:", line.decode("utf-8").strip()[-420:])
            result["line_bytes"] = len(line)
            bridge.on_device_event({"v": 1, "ev": "choose", "id": snap.ask.id, "choice": args.choice})
            say("device tapped", args.choice)
            while time.time() < deadline:
                kinds = [p["type"] for p in seen]
                if "message.complete" in kinds and bridge.snapshot().ask is None:
                    break
                await asyncio.sleep(0.1)
            kinds = [p["type"] for p in seen]
            tool = next((p["payload"] for p in seen if p["type"] == "tool.complete"), {})
            blocked = '"status": "blocked"' in str(tool.get("result", ""))
            result = {"ok": "approval.settled" in kinds and "message.complete" in kinds and bridge.snapshot().ask is None
                      and (blocked if args.choice == "deny" else True),
                      "events": kinds, "tool_blocked": blocked, "card_gone": bridge.snapshot().ask is None,
                      "line_bytes": result.get("line_bytes")}
        finally:
            watcher.cancel()
            bridge_task.cancel()
            await asyncio.gather(watcher, bridge_task, return_exceptions=True)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--timeout", type=float, default=120)
    ap.add_argument("--choice", default="deny", choices=("deny", "once"))
    sys.exit(asyncio.run(main(ap.parse_args())))
