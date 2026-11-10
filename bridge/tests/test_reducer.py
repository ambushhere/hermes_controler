import json
from pathlib import Path

import pytest

from hermes_desk.reducer import Reducer
from hermes_desk.snapshot import Ctx

FIXTURES = Path(__file__).parent / "fixtures"
USAGE = {"context_used": 114000, "context_max": 200000, "context_percent": 57}


def started(now=100.0):
    r = Reducer()
    r.apply("message.start", {}, now)
    return r


def test_starts_idle():
    s = Reducer().snapshot(0.0)
    assert (s.state, s.ctx, s.feed, s.step) == ("idle", None, [], 0)


def test_message_start_enters_working():
    s = started().snapshot(100.0)
    assert (s.state, s.step, s.feed, s.elapsed) == ("working", 0, [], 0)


def test_tool_start_adds_running_item():
    r = started()
    r.apply("tool.start", {"tool_id": "a", "name": "terminal", "preview": "git log -5"}, 101)
    s = r.snapshot(101)
    assert s.step == 1 and [(f.s, f.tool, f.text) for f in s.feed] == [("run", "terminal", "git log -5")]


def test_tool_text_falls_back_to_args_text_then_args():
    r = started()
    r.apply("tool.start", {"tool_id": "a", "name": "read_file", "args_text": "deploy.yml"}, 101)
    r.apply("tool.start", {"tool_id": "b", "name": "search", "args": {"query": "healthcheck"}}, 102)
    r.apply("tool.start", {"tool_id": "c", "name": "todo"}, 103)
    assert [f.text for f in r.snapshot(103).feed] == ["deploy.yml", "healthcheck", ""]


def test_tool_complete_marks_ok():
    r = started()
    r.apply("tool.start", {"tool_id": "a", "name": "terminal", "preview": "ls"}, 101)
    r.apply("tool.complete", {"tool_id": "a", "name": "terminal", "result": {"exit_code": 0}}, 102)
    assert r.snapshot(102).feed[0].s == "ok"


@pytest.mark.parametrize("result", [{"exit_code": 1}, {"error": "boom"}, '{"error": "denied"}'])
def test_tool_error_marks_err(result):
    r = started()
    r.apply("tool.start", {"tool_id": "a", "name": "terminal", "preview": "ls"}, 101)
    r.apply("tool.complete", {"tool_id": "a", "name": "terminal", "result": result}, 102)
    assert r.snapshot(102).feed[0].s == "err"


def test_tool_complete_without_start_is_ignored():
    r = started()
    r.apply("tool.complete", {"tool_id": "zzz", "name": "terminal"}, 101)
    assert r.snapshot(101).feed == []


def test_usage_sets_ctx():
    r = started()
    r.apply("session.usage", {"usage": USAGE}, 101)
    assert r.snapshot(101).ctx == Ctx(114000, 200000, 57)


@pytest.mark.parametrize("usage", [None, {}, {"context_used": 5, "context_max": 0},
                                   {"context_used": 5, "context_max": None}, {"context_max": "x"}])
def test_usage_without_max_is_none(usage):
    r = started()
    r.apply("session.usage", {"usage": usage}, 101)
    assert r.snapshot(101).ctx is None


def test_usage_percent_computed_when_missing():
    r = started()
    r.apply("session.usage", {"usage": {"context_used": 50000, "context_max": 200000}}, 101)
    assert r.snapshot(101).ctx == Ctx(50000, 200000, 25)


def test_missing_usage_keeps_previous_ctx():
    r = started()
    r.apply("session.usage", {"usage": USAGE}, 101)
    r.apply("session.usage", {"usage": None}, 102)
    assert r.snapshot(102).ctx == Ctx(114000, 200000, 57)


def test_complete_returns_to_idle_with_last_and_ctx():
    r = started()
    r.apply("tool.start", {"tool_id": "a", "name": "terminal", "preview": "ls"}, 101)
    r.apply("tool.complete", {"tool_id": "a", "name": "terminal"}, 102)
    r.apply("message.complete", {"text": "Готово, тесты прошли.", "status": "complete", "usage": USAGE}, 110)
    s = r.snapshot(110)
    assert s.state == "idle" and s.last == "Готово, тесты прошли." and s.text == "Готово, тесты прошли."
    assert s.ctx.pct == 57 and s.step == 1 and s.elapsed == 10


def test_interrupted_holds_stopped_5s():
    r = started(0.0)
    r.apply("tool.start", {"tool_id": "a", "name": "terminal", "preview": "sleep 99"}, 5)
    r.apply("message.complete", {"text": "", "status": "interrupted"}, 10)
    assert r.snapshot(14.9).state == "stopped"
    assert "шаге 1" in r.snapshot(14.9).last
    assert r.snapshot(15.1).state == "idle"


def test_error_turn_goes_idle_with_error_text():
    r = started()
    r.apply("message.complete", {"text": "", "status": "error", "error": "provider timeout"}, 105)
    s = r.snapshot(105)
    assert s.state == "idle" and "provider timeout" in s.last


def test_new_turn_clears_feed_and_text():
    r = started()
    r.apply("tool.start", {"tool_id": "a", "name": "terminal", "preview": "ls"}, 101)
    r.apply("message.complete", {"text": "ok", "status": "complete"}, 102)
    r.apply("message.start", {}, 200)
    s = r.snapshot(203)
    assert (s.state, s.feed, s.step, s.text, s.elapsed) == ("working", [], 0, "", 3)


def test_listening_and_partial():
    r = Reducer()
    r.apply("wake.detected", {"phrase": "hey hermes", "start_new_session": False}, 1)
    assert r.snapshot(1).state == "listening"
    r.apply("voice.partial", {"text": "найди"}, 2)
    assert r.snapshot(2).text == "найди"


def test_voice_status_idle_leaves_listening():
    r = Reducer()
    r.apply("voice.status", {"state": "listening"}, 1)
    assert r.snapshot(1).state == "listening"
    r.apply("voice.status", {"state": "idle"}, 2)
    assert r.snapshot(2).state == "idle"


def test_transcript_becomes_task():
    r = Reducer()
    r.apply("voice.status", {"state": "listening"}, 1)
    r.apply("voice.transcript", {"text": "найди, почему падает деплой"}, 2)
    r.apply("message.start", {}, 3)
    assert r.snapshot(3).task == "найди, почему падает деплой"


def test_set_task_survives_message_start():
    r = Reducer()
    r.set_task("обнови документацию")
    r.apply("message.start", {}, 1)
    assert r.snapshot(1).task == "обнови документацию"


def test_speaking_from_audio_outside_turn():
    r = started()
    r.apply("message.complete", {"text": "Готово.", "status": "complete"}, 110)
    r.set_audio(mic=False, spk=True, now=111)
    assert r.snapshot(111).state == "speaking" and r.snapshot(111).text == "Готово."
    r.set_audio(mic=False, spk=False, now=120)
    assert r.snapshot(120.5).state == "speaking"      # пауза между фразами короче 1 с
    assert r.snapshot(121.1).state == "idle"


def test_audio_during_turn_does_not_leave_working():
    r = started()
    r.set_audio(mic=False, spk=True, now=101)
    assert r.snapshot(101).state == "working"


def test_gateway_down_is_error():
    r = started()
    r.set_gateway_ok(False)
    s = r.snapshot(101)
    assert s.state == "error" and s.last == "нет связи с Hermes"
    r.set_gateway_ok(True)
    assert r.snapshot(102).state == "working"


def test_unknown_event_ignored():
    r = started()
    before = r.snapshot(101)
    r.apply("pet.changed", {"anything": [1, 2, 3]}, 101)
    r.apply("tool.start", "not a dict", 101)
    r.apply("tool.start", None, 101)
    assert r.snapshot(101) == before


def test_elapsed_counts_from_start():
    assert started(100.0).snapshot(172.4).elapsed == 72


def test_reset_clears_turn_state():
    r = started()
    r.apply("tool.start", {"tool_id": "a", "name": "terminal", "preview": "ls"}, 101)
    r.apply("session.usage", {"usage": USAGE}, 101)
    r.reset()
    s = r.snapshot(102)
    assert (s.state, s.feed, s.ctx, s.task) == ("idle", [], None, "")


@pytest.mark.skipif(not (FIXTURES / "turn_tools.jsonl").exists(), reason="трасса живого хода ещё не записана")
def test_tool_turn_from_trace():
    r = Reducer()
    seen_working = seen_run = False
    rows = [json.loads(line) for line in open(FIXTURES / "turn_tools.jsonl", encoding="utf-8")]
    for row in rows:
        r.apply(row["event"], row["payload"], row["t"])
        s = r.snapshot(row["t"])
        s.to_line()                                   # любой промежуточный снимок сериализуется
        seen_working |= s.state == "working" and s.step >= 1
        seen_run |= bool(s.feed) and s.feed[-1].s == "run"
    final = r.snapshot(rows[-1]["t"] + 6)
    assert seen_working and seen_run
    assert final.state == "idle" and all(f.s in ("ok", "err") for f in final.feed)
    assert final.ctx is not None and 0 < final.ctx.pct <= 100


# ---- bridge.sync: шлюз сообщил, идёт ли ход, при подключении к сессии -----------------
def test_sync_not_running_ends_stuck_turn():
    r = started()
    r.apply("tool.start", {"tool_id": "a", "name": "terminal", "preview": "ls"}, 101)
    r.apply("bridge.sync", {"running": False}, 105)
    s = r.snapshot(105)
    assert s.state == "idle" and all(f.s != "run" for f in s.feed)


def test_sync_running_while_idle_starts_turn():
    r = Reducer()
    r.apply("bridge.sync", {"running": True}, 50)
    assert r.snapshot(50).state == "working"


def test_sync_running_keeps_existing_turn_details():
    r = started(100.0)
    r.set_task("задание")
    r.apply("tool.start", {"tool_id": "a", "name": "terminal", "preview": "ls"}, 101)
    r.apply("bridge.sync", {"running": True}, 112)
    s = r.snapshot(112)
    assert s.state == "working" and s.step == 1 and len(s.feed) == 1 and s.elapsed == 12


def test_sync_not_running_when_idle_is_noop():
    r = Reducer()
    r.apply("message.complete", {"text": "готово", "status": "complete"}, 1)
    before = r.snapshot(2)
    r.apply("bridge.sync", {"running": False}, 2)
    assert r.snapshot(2) == before


def test_usage_with_zero_max_after_a_value_goes_null():
    r = started()
    r.apply("session.usage", {"usage": USAGE}, 101)
    r.apply("session.usage", {"usage": {"context_used": 5, "context_max": 0}}, 102)
    assert r.snapshot(102).ctx is None
