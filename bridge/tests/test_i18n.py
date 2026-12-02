import re

import pytest

from hermes_desk import i18n
from hermes_desk.app import Bridge
from hermes_desk.asks import from_request
from hermes_desk.humanize import ACTIONS, PREFIXES, action
from hermes_desk.reducer import Reducer
from hermes_desk.snapshot import ASK_LABEL_MAX, SESS_ACT_MAX, TOOL_MAX, clean
from hermes_desk.stopword import STOP, WAKE, match_phrase

CYR = re.compile("[\u0400-\u04ff]")


def test_every_string_exists_in_every_language():
    keys = set(i18n.STRINGS["en"])
    for lang in i18n.LANGS:
        assert set(i18n.STRINGS[lang]) == keys, lang
        assert set(ACTIONS[lang]) == set(ACTIONS["en"]), lang
        assert [p for p, _ in PREFIXES[lang]] == [p for p, _ in PREFIXES["en"]], lang


def test_english_strings_have_no_cyrillic_and_fit_the_screen():
    assert not any(CYR.search(v) for v in i18n.STRINGS["en"].values())
    for lang in i18n.LANGS:
        for label in [*ACTIONS[lang].values(), *(label for _, label in PREFIXES[lang])]:
            assert clean(label, TOOL_MAX) == label and len(label) <= SESS_ACT_MAX, label
        for key in ("allow", "deny"):
            assert len(i18n.tr(lang, key)) <= ASK_LABEL_MAX


@pytest.mark.parametrize("value, expected", [
    ("ru", "ru"), ("ru-RU", "ru"), ("Russian_Russia", "ru"), ("en_US", "en"), ("de", "en"), (None, "en"), ("", "en")])
def test_norm(value, expected):
    assert i18n.norm(value) == expected


def test_resolve_order(monkeypatch):
    monkeypatch.setattr(i18n, "system_lang", lambda: "ru")
    assert i18n.resolve("en", {"lang": "ru"}) == "en"            # флаг важнее сохранённого
    assert i18n.resolve(None, {"lang": "en"}) == "en"            # сохранённое важнее системы
    assert i18n.resolve(None, {"lang": "xx"}) == "ru"
    assert i18n.resolve(None, {}) == "ru"


def test_system_lang_is_a_known_language():
    assert i18n.system_lang() in i18n.LANGS


def test_humanize_english():
    assert action("patch", lang="en") == "Editing file"
    assert action("mcp__kanban__kanban_create", lang="en") == "Kanban"
    assert action("tool_call", {"calls": [{"name": "web_search"}]}, "en") == "Web search"
    assert action("", lang="en") == "Tool"
    assert action("patch") == "Правлю файл"                     # по умолчанию - как раньше


def test_reducer_english_summaries():
    r = Reducer("en")
    r.apply("message.start", {}, 0)
    r.apply("tool.start", {"name": "terminal", "tool_id": "t1", "context": "ls"}, 1)
    r.apply("message.complete", {"status": "interrupted"}, 2)
    snap = r.snapshot(2)
    assert snap.feed[0].tool == "Command" and snap.last == "at step 1 — Command"
    r.set_gateway_ok(False)
    assert r.snapshot(3).last == "no link to Hermes"


def test_english_approval_card():
    ask = from_request("s", "approval", {"prompt_id": "p", "command": "rm -rf x", "choices": ["once", "deny"]}, 0, "en")
    assert [label for _, label, _ in ask.choices] == ["Allow", "Deny"]
    ask = from_request("s", "clarify", {"prompt_id": "q", "choices": ["a", "b", "c", "d"]}, 0, "en")
    assert ask.text == "The agent is waiting for an answer" and ask.detail == "answer in Hermes Desktop"


class _Gateway:
    prompts: dict = {}


def test_bridge_sends_lang_and_english_rows():
    bridge = Bridge(_Gateway(), clock=lambda: 0.0, lang="en")
    bridge.on_session("a")
    bridge.on_listing([{"id": "a", "status": "idle"}, {"id": "b", "status": "working"}])
    snap = bridge.snapshot()
    assert snap.to_dict()["lang"] == "en"
    assert [(r.title, r.act) for r in snap.sess] == [("New session", "idle"), ("New session", "working")]


def test_set_lang_switches_existing_reducers():
    bridge = Bridge(_Gateway(), clock=lambda: 0.0)
    bridge.on_session("a")
    bridge.on_other_event("b", "message.start", {})
    bridge.set_lang("en")
    assert bridge.reducer.lang == bridge.others["b"].lang == bridge.asks.lang == "en"
    assert bridge.snapshot().lang == "en"


@pytest.mark.parametrize("text, expected", [
    ("hey hermes", WAKE), ("okay hey hermes what's up", WAKE), ("hi hermes", WAKE), ("hey her mes", WAKE),
    ("hermes stop", STOP), ("hey hermes stop", STOP), ("hermes's stop", STOP),
    ("hey there", None), ("hermes is a god", None), ("stop hermes", None), ("hey hermeneutics", None)])
def test_match_phrase_english(text, expected):
    assert match_phrase(text, "en") == expected


def test_russian_phrases_are_not_heard_in_english_mode():
    assert match_phrase("эй гермес", "en") is None and match_phrase("hey hermes", "ru") is None
