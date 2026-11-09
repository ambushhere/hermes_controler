"""Проба живого шлюза Hermes. Запускать Python-ом из venv Hermes:

    %LOCALAPPDATA%\\hermes\\hermes-agent\\venv\\Scripts\\python.exe bridge/tools/probe.py --list
    ... probe.py --watch 120 --out trace.jsonl [--session ID]
    ... probe.py --rpc session.usage --session ID

По умолчанию только читает. Ничего не создаёт и не отправляет в разговор.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

HERMES_SRC = Path(os.environ.get("LOCALAPPDATA", "")) / "hermes" / "hermes-agent"
sys.path.insert(0, str(HERMES_SRC))


def short(obj, limit=600):
    text = json.dumps(obj, ensure_ascii=False, default=str)
    return text if len(text) <= limit else text[:limit] + f"… (+{len(text) - limit})"


async def main(args):
    from hermes_cli.gateway_client import GatewayClientError, connect_gateway

    async with connect_gateway() as gw:
        print("connected", file=sys.stderr)
        if args.list:
            for method, params in (("session.active_list", {}), ("session.list", {"limit": 5})):
                try:
                    print(method, "→", short(await gw.rpc(method, **params), 3000))
                except Exception as exc:  # noqa: BLE001 - проба: показываем любую ошибку
                    print(method, "✗", type(exc).__name__, exc)
            return
        if args.rpc:
            params = json.loads(args.params)
            if args.session:
                params.setdefault("session_id", args.session)
            print(args.rpc, "→", short(await gw.rpc(args.rpc, **params), 6000))
            return
        sid = args.session
        if args.resume:
            res = await gw.rpc("session.resume", session_id=sid)
            print("session.resume keys:", sorted(res), file=sys.stderr)
            rest = {k: v for k, v in res.items() if k != "messages"}
            print("session.resume (без messages):", short(rest, 5000), file=sys.stderr)
        if args.follow:
            seen = set()

            async def follow():
                while True:
                    try:
                        listing = await gw.rpc("session.active_list")
                        for s in listing.get("sessions", []):
                            if s.get("source") != "api_server" and s["id"] not in seen:
                                seen.add(s["id"])
                                await gw.rpc("session.resume", session_id=s["id"])
                                print("attached", s["id"][:24], s.get("title"), file=sys.stderr)
                    except Exception as exc:  # noqa: BLE001
                        print("follow:", type(exc).__name__, exc, file=sys.stderr)
                    await asyncio.sleep(3)

            follower = asyncio.create_task(follow())  # noqa: F841 - живёт до конца пробы
        out = open(args.out, "w", encoding="utf-8") if args.out else None
        deadline = time.time() + args.watch
        while time.time() < deadline:
            try:
                frame = await asyncio.wait_for(gw.events.get(), timeout=max(0.1, deadline - time.time()))
            except asyncio.TimeoutError:
                break
            if isinstance(frame, GatewayClientError):
                print("disconnected:", frame, file=sys.stderr)
                break
            row = {"t": round(time.time(), 3), "frame": frame}
            if out:
                out.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
                out.flush()
            print(short(frame, 300))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--rpc")
    ap.add_argument("--params", default="{}")
    ap.add_argument("--session")
    ap.add_argument("--resume", action="store_true", help="подключиться зрителем к --session")
    ap.add_argument("--follow", action="store_true", help="подключаться ко всем живым сессиям, кроме api_server")
    ap.add_argument("--watch", type=float, default=30)
    ap.add_argument("--out")
    asyncio.run(main(ap.parse_args()))
