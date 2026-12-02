"""Живая запись подтверждения (bridge/tools/probe_approval.py, 2026-12-01): что шлёт шлюз и что он принял.

Фикстура tests/fixtures/approval_deny_live.jsonl - кадры одной сессии: approval.request ->
approval.respond(deny) -> approval.settled -> tool.complete(blocked) -> message.complete.
"""
import asyncio
import json
from pathlib import Path

from hermes_desk.app import Bridge
from test_gateway import FakeClient, Rig, sess   # tests/ без __init__: pytest кладёт папку в sys.path

FIXTURE = Path(__file__).parent / "fixtures" / "approval_deny_live.jsonl"
ROWS = [json.loads(line) for line in FIXTURE.read_text(encoding="utf-8").splitlines() if line.strip()]
EVENTS = [row["frame"] for row in ROWS if row["dir"] == "event"]
SID = EVENTS[0]["params"]["session_id"]


def kinds():
    return [frame["params"]["type"] for frame in EVENTS]


def payload(kind):
    return next(frame["params"]["payload"] for frame in EVENTS if frame["params"]["type"] == kind)


def rpc(method):
    return next(row["frame"]["params"] for row in ROWS if row["dir"] == "rpc" and row["frame"]["method"] == method)


def result(method):
    return next(row["frame"][method] for row in ROWS if row["dir"] == "result" and method in row["frame"])


def test_live_order_request_settled_then_complete():
    order = [k for k in kinds() if k in ("approval.request", "approval.settled", "tool.complete", "message.complete")]
    assert order == ["approval.request", "approval.settled", "tool.complete", "message.complete"]


def test_live_request_payload_shape():
    request = payload("approval.request")
    assert request["kind"] == "approval"
    assert isinstance(request["prompt_id"], str) and request["prompt_id"]
    assert set(request["choices"]) <= {"once", "session", "always", "deny"}
    assert request["choices"] == ["once", "deny"]          # manual-only команда: session/always не предлагаются
    assert request["timeout_s"] == 60                       # approvals.timeout: дольше ждать нельзя
    assert request["command"] and request["description"]


def test_live_respond_uses_exact_keys_and_is_resolved():
    answer = rpc("approval.respond")
    assert set(answer) == {"session_id", "execution_generation", "prompt_id", "choice"}
    request = payload("approval.request")
    assert answer["prompt_id"] == request["prompt_id"]
    assert answer["execution_generation"] == request["execution_generation"]
    assert answer["session_id"] == SID and answer["choice"] == "deny"
    assert result("approval.respond") == {"status": "resolved", "prompt_id": request["prompt_id"]}


def test_live_settled_names_same_prompt_and_tool_was_blocked():
    assert payload("approval.settled")["prompt_id"] == payload("approval.request")["prompt_id"]
    tool = payload("tool.complete")
    assert tool["is_error"] is True
    assert json.loads(tool["result"])["status"] == "blocked"


async def test_gateway_forwards_live_approval_events_and_tracks_generation():
    client = FakeClient([sess(SID, 99)], generation=1)
    for frame in EVENTS:
        client.events.put_nowait(frame)
    rig = Rig([client])
    assert await rig.run_until(lambda: any(kind == "message.complete" for kind, _ in rig.events))
    forwarded = {kind: data for kind, data in rig.events}
    assert forwarded["approval.request"] == payload("approval.request")
    assert forwarded["approval.settled"] == payload("approval.settled")
    assert rig.gw.generation == payload("approval.request")["execution_generation"]


class AnsweringGateway:
    """Шлюз из записи: на respond отвечает так же, как живой."""

    def __init__(self):
        self.calls = []

    async def respond(self, sid, prompt_id, generation, kind, value):
        self.calls.append({"session_id": sid, "execution_generation": generation, "prompt_id": prompt_id,
                           "choice": value})
        return "resolved"


async def test_live_trace_through_bridge_tap_deny_sends_recorded_answer():
    gw = AnsweringGateway()
    bridge = Bridge(gw, clock=lambda: 100.0)
    bridge.on_session(SID)
    for frame in EVENTS:
        params = frame["params"]
        bridge.on_gateway_event(params["type"], params["payload"])
        if params["type"] == "approval.request":
            ask = bridge.snapshot().ask
            assert ask is not None and ask.kind == "approval"
            bridge.on_device_event({"v": 1, "ev": "choose", "id": ask.id, "choice": "deny"})
            for _ in range(5):
                await asyncio.sleep(0)
            assert gw.calls == [rpc("approval.respond")]          # ровно то, что принял живой шлюз
        if params["type"] == "approval.settled":
            assert bridge.snapshot().ask is None
    assert bridge.snapshot().ask is None and bridge.snapshot().state == "idle"
