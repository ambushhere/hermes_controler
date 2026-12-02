import glob
import json
from pathlib import Path

import pytest

from hermes_desk.snapshot import Ask, AskChoice, Ctx, FeedItem, SessionRow, Snapshot, clean, from_dict

SAMPLES = sorted(glob.glob(str(Path(__file__).parents[2] / "protocol" / "samples" / "*.json")))


def test_clean_multiline_and_emoji():
    assert clean("git\nlog  -5 🚀", 28) == "git log -5 ?"


def test_clean_truncates_with_ellipsis():
    assert clean("x" * 40, 28) == "x" * 27 + "…"


def test_clean_keeps_cyrillic_and_punctuation():
    assert clean("«Привет» — №5…", 28) == "«Привет» — №5…"


def test_clean_handles_none_and_non_string():
    assert clean(None, 10) == ""
    assert clean(12345, 10) == "12345"


def test_to_line_limits_and_size():
    s = Snapshot("working", Ctx(114000, 200000, 57), "з" * 100,
                 [FeedItem("ok", "д" * 40, "а" * 99)] * 9, 4, 72, "т" * 999, "л" * 99,
                 "н" * 99, [SessionRow("с" * 99, "working", "д" * 99, 7, True)] * 9)
    line = s.to_line()
    d = json.loads(line)
    assert line.endswith(b"\n") and len(line) <= 3072              # худший случай кириллицей влезает в строку
    assert len(d["task"]) == 31 and len(d["feed"]) == 5 and len(d["title"]) == 32
    assert len(d["feed"][0]["tool"]) == 16 and len(d["feed"][0]["text"]) == 28
    assert len(d["sess"]) == 4 and len(d["sess"][0]["t"]) == 20 and len(d["sess"][0]["a"]) == 16
    assert len(d["text"]) == 240 and len(d["last"]) == 30 and d["v"] == 1


def test_to_line_keeps_last_five_feed_items():
    feed = [FeedItem("ok", "t", str(i)) for i in range(9)]
    d = json.loads(Snapshot("working", None, "", feed, 9, 0, "", "").to_line())
    assert [f["text"] for f in d["feed"]] == ["4", "5", "6", "7", "8"]


def test_ctx_none_serializes_null():
    assert json.loads(Snapshot("idle", None, "", [], 0, 0, "", "").to_line())["ctx"] is None


def test_ctx_pct_clamped():
    d = json.loads(Snapshot("idle", Ctx(300, 200, 150), "", [], 0, 0, "", "").to_line())
    assert d["ctx"]["pct"] == 100


def test_unknown_state_rejected():
    with pytest.raises(ValueError):
        Snapshot("dancing", None, "", [], 0, 0, "", "").to_line()


@pytest.mark.parametrize("path", SAMPLES, ids=lambda p: Path(p).stem)
def test_samples_roundtrip(path):
    original = json.load(open(path, encoding="utf-8"))
    assert json.loads(from_dict(original).to_line()) == original


def test_nine_samples_present():
    assert len(SAMPLES) == 9                     # восемь экранов макета + карточка запроса (ask.json)


def test_unknown_theme_falls_back_to_orb():
    assert json.loads(Snapshot("idle", None, "", [], 0, 0, "", "", theme="neon").to_line())["theme"] == "orb"


def test_no_ask_means_no_field():
    assert "ask" not in json.loads(Snapshot("idle").to_line())     # старые снимки не меняются


def test_ask_limits_and_worst_case_line():
    s = Snapshot("working", Ctx(114000, 200000, 57), "з" * 100,
                 [FeedItem("ok", "д" * 40, "а" * 99)] * 9, 4, 72, "т" * 999, "л" * 99,
                 "н" * 99, [SessionRow("с" * 99, "working", "д" * 99, 7, True)] * 9,
                 ask=Ask("ж" * 99, "clarify", "в" * 999, "д" * 999, [AskChoice("к" * 99, "м" * 99)] * 5))
    line = s.to_line()
    a = json.loads(line)["ask"]
    assert len(line) <= 3072                                    # с карточкой худший случай тоже влезает
    assert len(a["id"]) == 40 and len(a["text"]) == 72 and len(a["detail"]) == 120
    assert len(a["choices"]) == 3 and len(a["choices"][0]["k"]) == 8 and len(a["choices"][0]["t"]) == 20


def test_ask_unknown_kind_falls_back_to_approval():
    d = json.loads(Snapshot("idle", ask=Ask("x", "poll", "?")).to_line())
    assert d["ask"] == {"id": "x", "kind": "approval", "text": "?", "detail": "", "choices": []}


EN_SAMPLES = sorted(glob.glob(str(Path(__file__).parents[2] / "protocol" / "samples" / "en" / "*.json")))


def test_english_samples_mirror_russian_ones():
    assert [Path(p).name for p in EN_SAMPLES] == [Path(p).name for p in SAMPLES]


@pytest.mark.parametrize("path", EN_SAMPLES, ids=lambda p: "en-" + Path(p).stem)
def test_english_samples_roundtrip_and_have_no_cyrillic(path):
    original = json.load(open(path, encoding="utf-8"))
    assert original["lang"] == "en"
    assert json.loads(from_dict(original).to_line()) == original
    assert not any("\u0400" <= ch <= "\u04ff" for ch in json.dumps(original, ensure_ascii=False))


def test_lang_field_defaults_and_unknown():
    assert Snapshot().to_dict()["lang"] == "ru"                    # так говорили мосты до 0.6.0
    assert Snapshot(lang="en").to_dict()["lang"] == "en"
    assert Snapshot(lang="de").to_dict()["lang"] == "ru"
    assert from_dict({"state": "idle"}).lang == "ru"
