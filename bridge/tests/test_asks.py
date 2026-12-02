import json
from pathlib import Path

from hermes_desk.asks import DEFAULT_TIMEOUT_S, GRACE_S, AskBook, from_request
from hermes_desk.i18n import tr

NO_BUTTONS = tr("ru", "answer_in_desktop")

LIVE = json.loads((Path(__file__).parents[2] / "protocol" / "samples" / "gateway" / "approval.json")
                  .read_text(encoding="utf-8"))
REQUEST = LIVE["approval.request"]["params"]["payload"]          # настоящий payload шлюза


def approval(pid="p1", choices=("once", "session", "always", "deny"), **extra):
    return {"kind": "approval", "prompt_id": pid, "execution_generation": 2, "command": "rm -rf build",
            "description": "recursive delete", "choices": list(choices), "timeout_s": 60, **extra}


def clarify(pid="c1", choices=("да", "нет"), multi=False):
    return {"kind": "clarify", "prompt_id": pid, "execution_generation": 3, "question": "Удалить старые логи?",
            "choices": list(choices), "multi_select": multi}


def test_live_request_becomes_card_with_once_and_deny():
    ask = from_request("s", "approval", REQUEST, 100.0)
    assert ask.prompt_id == REQUEST["prompt_id"] and ask.generation == REQUEST["execution_generation"]
    assert ask.text == REQUEST["command"] and ask.detail == REQUEST["description"]
    assert [(k, label) for k, label, _ in ask.choices] == [("once", "Разрешить"), ("deny", "Нет")]
    assert ask.expires_at == 100.0 + 60 + GRACE_S


def test_board_never_offers_session_or_always():
    ask = from_request("s", "approval", approval(), 0.0)
    assert [v for _, _, v in ask.choices] == ["once", "deny"]


def test_approval_without_deny_has_no_buttons():
    ask = from_request("s", "approval", approval(choices=("once",)), 0.0)
    assert ask.choices == [] and NO_BUTTONS in ask.detail


def test_clarify_with_few_choices_gets_buttons_answering_with_text():
    ask = from_request("s", "clarify", clarify(), 0.0)
    assert ask.text == "Удалить старые логи?" and ask.generation == 3
    assert ask.choices == [("1", "да", "да"), ("2", "нет", "нет")] and ask.value("2") == "нет"
    assert ask.expires_at == DEFAULT_TIMEOUT_S + GRACE_S          # без timeout_s - запасной срок


def test_clarify_free_text_or_multi_select_or_many_choices_has_no_buttons():
    for payload in (clarify(choices=()), clarify(multi=True), clarify(choices=("a", "b", "c", "d"))):
        ask = from_request("s", "clarify", payload, 0.0)
        assert ask.choices == [] and ask.detail == NO_BUTTONS


def test_incomplete_requests_ignored():
    assert from_request("s", "approval", {"kind": "approval"}, 0) is None
    assert from_request("", "approval", approval(), 0) is None
    assert from_request("s", "approval", {"kind": "secret", "prompt_id": "x"}, 0) is None
    assert from_request("s", "approval", "junk", 0) is None


def test_book_fifo_dedupe_settle_and_expiry():
    book = AskBook()
    assert book.add("a", "approval", approval("p1"), 0.0) is not None
    assert book.add("a", "approval", approval("p1"), 1.0) is None          # повтор при переподключении
    assert book.add("b", "clarify", clarify("c1"), 1.0) is not None
    assert book.current(2.0).prompt_id == "p1"                              # самый старый первым
    book.settle("b", {"prompt_id": "p1"})                                   # чужая сессия: не снимает
    assert book.current(2.0).prompt_id == "p1"
    book.settle("a", {"prompt_id": "p1"})
    assert book.current(2.0).prompt_id == "c1"
    assert book.current(DEFAULT_TIMEOUT_S + GRACE_S + 1.0) is None and len(book) == 0   # истёк сам


def test_book_drop_and_keep_sessions():
    book = AskBook()
    book.add("a", "approval", approval("p1"), 0.0)
    book.add("b", "approval", approval("p2"), 0.0)
    book.keep_sessions({"b"})
    assert [a.sid for a in book._open] == ["b"]
    book.drop_session("b")
    assert book.current(0.0) is None
