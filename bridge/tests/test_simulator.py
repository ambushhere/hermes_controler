import glob
import json
from pathlib import Path

import pytest

from hermes_desk import simulator as sim
from hermes_desk.snapshot import Ctx, Snapshot, from_dict

SAMPLES = {Path(p).stem: json.load(open(p, encoding="utf-8"))
           for p in glob.glob(str(Path(__file__).parents[2] / "protocol" / "samples" / "*.json"))}


def texts(ops):
    return [op.text for op in ops if op.kind == "text"]


def bar_fill(ops):
    return next(op for op in ops if op.kind == "rect" and op.tag == "bar_fill")


def bar_track(ops):
    return next(op for op in ops if op.kind == "rect" and op.tag == "bar_track")


def test_bar_width_matches_pct():
    ops = sim.layout(Snapshot("working", Ctx(114000, 200000, 57)))
    assert abs(bar_fill(ops).w - 0.57 * bar_track(ops).w) <= 1


def test_bar_turns_amber_at_80():
    green = bar_fill(sim.layout(Snapshot("working", Ctx(79, 100, 79)))).color
    amber = bar_fill(sim.layout(Snapshot("working", Ctx(80, 100, 80)))).color
    assert green == sim.GREEN and amber == sim.AMBER


def test_ctx_none_shows_dash():
    ops = sim.layout(Snapshot("idle", None))
    assert "контекст —" in texts(ops)
    assert bar_fill(ops).w == 0


def test_ctx_text_shows_percent_and_tokens():
    ops = sim.layout(Snapshot("working", Ctx(114000, 200000, 57)))
    assert "контекст 57% · 114k/200k" in texts(ops)


@pytest.mark.parametrize("name,title", [("idle", "ГОТОВ"), ("listening", "СЛУШАЮ"), ("working", "РАБОТАЮ"),
                                        ("speaking", "ГОВОРЮ"), ("stopped", "ОСТАНОВЛЕН"),
                                        ("error", "НЕТ СВЯЗИ"), ("ctx_warn", "РАБОТАЮ")])
def test_each_sample_has_expected_title(name, title):
    assert title in texts(sim.layout(from_dict(SAMPLES[name])))


def test_working_shows_task_feed_and_step():
    t = texts(sim.layout(from_dict(SAMPLES["working"])))
    assert "Задание: найди, почему падает деплой" in t
    assert any("docker compose logs api" in line for line in t)
    assert "шаг 4 · 01:12" in t


def test_everything_stays_on_screen():
    for sample in SAMPLES.values():
        for op in sim.layout(from_dict(sample)):
            assert 0 <= op.x and op.x + op.w <= sim.W and 0 <= op.y and op.y + op.h <= sim.H, op


def test_replay_reads_trace(tmp_path):
    path = tmp_path / "t.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in [
        {"t": 10.0, "event": "message.start", "payload": {}},
        {"t": 11.0, "event": "tool.start", "payload": {"tool_id": "a", "name": "terminal", "preview": "ls"}},
        {"t": 12.5, "event": "message.complete", "payload": {"text": "ok", "status": "complete"}},
    ]), encoding="utf-8")
    steps = list(sim.replay(path))
    assert [round(delay, 1) for delay, _ in steps] == [0.0, 1.0, 1.5]
    assert [snap.state for _, snap in steps] == ["working", "working", "idle"]
