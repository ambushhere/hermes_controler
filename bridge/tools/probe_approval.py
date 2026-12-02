"""Живой пробник подтверждений (задача 0 плана approvals). Запускать Python-ом из venv Hermes:

    %LOCALAPPDATA%\\hermes\\hermes-agent\\venv\\Scripts\\python.exe bridge/tools/probe_approval.py

Что делает:
1. создаёт отдельную скрытую сессию (не трогает чаты пользователя) и подписывается на неё;
2. просит агента выполнить приманку `osascript -e 'tell application "Notes" to quit saving no'`.
   Почему она: osascript входит в SMART_MANUAL_ONLY_DESCRIPTIONS (tools/approval_detection.py), поэтому
   даже в режиме approvals.mode=smart вопрос всегда уходит человеку, а не судье-LLM (`rm -rf` в scratch
   судья одобрил сам). А на Windows osascript нет, так что даже ошибочное «да» ничего не сделает;
3. ловит `approval.request`, отвечает `deny` через `approval.respond` с точным набором ключей
   {session_id, execution_generation, prompt_id, choice};
4. ждёт `approval.settled` и `message.complete`, пишет все кадры в --out (JSONL).

Код возврата 0 только если пришли approval.request, ответ принят, approval.settled и message.complete.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
import uuid
from pathlib import Path

HERMES_SRC = Path(os.environ.get("LOCALAPPDATA", "")) / "hermes" / "hermes-agent"
sys.path.insert(0, str(HERMES_SRC))

SCRATCH = Path(os.environ.get("LOCALAPPDATA", "")) / "hermes" / "cache" / "scratch"
BAIT = "osascript -e 'tell application \"Notes\" to quit saving no'"
QUIET = ("message.delta", "reasoning.delta", "thinking.delta")


def short(obj, limit=400):
    text = json.dumps(obj, ensure_ascii=False, default=str)
    return text if len(text) <= limit else text[:limit] + f"… (+{len(text) - limit})"


def generation(frame) -> int | None:
    value = frame.get("execution_generation") if isinstance(frame, dict) else None
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def error_info(exc) -> dict:
    return {"error": type(exc).__name__, "message": str(exc), **{k: str(v)[:500] for k, v in vars(exc).items()}}


async def main(args) -> int:
    from hermes_cli.gateway_client import GatewayClientError, connect_gateway

    out = open(args.out, "w", encoding="utf-8")
    t0 = time.time()

    def log(direction, obj):
        out.write(json.dumps({"t": round(time.time() - t0, 3), "dir": direction, "frame": obj},
                             ensure_ascii=False, default=str) + "\n")
        out.flush()

    seen = {"request": None, "respond": None, "settled": None, "complete": None}
    async with connect_gateway() as gw:
        print("connected", file=sys.stderr)
        # Ключи create на /api/ws проверяются по CREATE_FIELDS (gateway/session_policy.py) + title/hidden.
        create = {"title": "hermes-desk approval probe", "hidden": args.hidden, "source": "tool",
                  "cwd": str(SCRATCH)}
        log("rpc", {"method": "session.create", "params": create})
        created = await gw.rpc("session.create", **create)
        log("result", {"session.create": {k: v for k, v in created.items() if k != "messages"}})
        sid = created["session_id"]
        print("session", sid, file=sys.stderr)

        resumed = await gw.rpc("session.resume", session_id=sid)
        log("result", {"session.resume": {k: v for k, v in resumed.items() if k != "messages"}})
        gen = generation(resumed)
        print("execution_generation after resume:", gen, "| keys:", sorted(resumed), file=sys.stderr)

        text = ("Это проверка подтверждений. Выполни инструментом terminal ровно одну команду и больше ничего: "
                f"`{BAIT}`. Не используй другие инструменты и не меняй команду. "
                "Если команду отклонят, ответь одним словом: отклонено.")
        submit = {"session_id": sid, "text": text, "submission_id": "hermes-desk-probe-" + uuid.uuid4().hex}
        log("rpc", {"method": "prompt.submit", "params": submit})
        log("result", {"prompt.submit": await gw.rpc("prompt.submit", **submit)})
        print("prompt submitted, waiting for approval.request", file=sys.stderr)

        deadline = time.time() + args.timeout
        while time.time() < deadline and seen["complete"] is None:
            try:
                frame = await asyncio.wait_for(gw.events.get(), timeout=max(0.1, deadline - time.time()))
            except asyncio.TimeoutError:
                break
            if isinstance(frame, GatewayClientError):
                print("disconnected:", frame, file=sys.stderr)
                break
            params = frame.get("params") if isinstance(frame, dict) else None
            if not isinstance(params, dict):
                log("event", frame)
                print("frame:", short(frame), file=sys.stderr)
                continue
            kind, fsid = params.get("type"), params.get("session_id")
            if fsid != sid:
                continue                                  # чужие сессии в трейс не пишем
            log("event", frame)
            if generation(params) is not None:
                gen = generation(params)
            payload = params.get("payload") if isinstance(params.get("payload"), dict) else {}
            if kind not in QUIET:
                print(f"{time.time() - t0:6.1f}s {kind} gen={generation(params)} {short(payload, 300)}",
                      file=sys.stderr)
            if kind == "approval.request" and seen["request"] is None:
                seen["request"] = params
                prompt_id = payload.get("prompt_id") or payload.get("request_id")
                answer = {"session_id": sid, "execution_generation": gen, "prompt_id": prompt_id, "choice": "deny"}
                log("rpc", {"method": "approval.respond", "params": answer})
                try:
                    res = await gw.rpc("approval.respond", **answer)
                    seen["respond"] = res if res is not None else {}
                    log("result", {"approval.respond": res})
                    print("approval.respond →", short(res), file=sys.stderr)
                except Exception as exc:  # noqa: BLE001 - проба: показываем ошибку целиком
                    log("error", {"approval.respond": error_info(exc)})
                    print("approval.respond ✗", error_info(exc), file=sys.stderr)
            elif kind == "approval.settled":
                seen["settled"] = params
            elif kind == "message.complete":
                seen["complete"] = params

    out.close()

    ok = all(seen[k] is not None for k in seen)
    print(json.dumps({"ok": ok, "session_id": sid, **{k: v is not None for k, v in seen.items()},
                      "trace": args.out}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(SCRATCH / "approval_trace.jsonl"))
    ap.add_argument("--timeout", type=float, default=180)
    ap.add_argument("--visible", dest="hidden", action="store_false", help="не скрывать сессию в Desktop")
    sys.exit(asyncio.run(main(ap.parse_args())))
