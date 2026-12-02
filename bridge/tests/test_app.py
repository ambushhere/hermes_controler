import asyncio

import serial

from hermes_desk.app import Bridge, supervise
from hermes_desk.gateway import BUSY, RECORDING, VOICE_OFF
from hermes_desk.link import DeviceLink


class FakeGateway:
    def __init__(self, record=RECORDING, interrupt_ok=True):
        self.calls = []
        self.record_status, self.interrupt_ok = record, interrupt_ok

    async def record(self):
        self.calls.append("record")
        return self.record_status

    async def submit(self, text):
        self.calls.append(("submit", text))
        return True

    async def interrupt(self):
        self.calls.append("interrupt")
        return self.interrupt_ok

    respond_status = "resolved"

    async def respond(self, sid, prompt_id, generation, kind, value):
        self.calls.append(("respond", sid, prompt_id, generation, kind, value))
        return self.respond_status


async def settle():
    for _ in range(5):
        await asyncio.sleep(0)


def make(**kw):
    now = [100.0]
    gw = FakeGateway(**kw)
    return Bridge(gw, clock=lambda: now[0]), gw, now


async def test_tap_calls_record_and_hold_calls_interrupt():
    bridge, gw, _ = make()
    bridge.on_device_event({"v": 1, "ev": "tap"})
    bridge.on_device_event({"v": 1, "ev": "hold"})
    await settle()
    assert gw.calls == ["record", "interrupt"]


async def test_stop_phrase_calls_interrupt():
    bridge, gw, _ = make()
    bridge.on_stop_phrase()
    await settle()
    assert gw.calls == ["interrupt"]


async def test_tap_refused_shows_hint():
    bridge, gw, _ = make(record=VOICE_OFF)
    bridge.on_device_event({"v": 1, "ev": "tap"})
    await settle()
    assert "/voice on" in bridge.snapshot().last        # Hermes отказывает (код 4015), пока голосовой режим выключен


async def test_hint_expires_after_four_seconds():
    bridge, gw, now = make(record=VOICE_OFF)
    bridge.on_gateway_event("message.start", {})
    bridge.on_gateway_event("message.complete", {"text": "готово", "status": "complete"})
    bridge.on_device_event({"v": 1, "ev": "tap"})
    await settle()
    now[0] += 4.1
    assert bridge.snapshot().last == "готово"


async def test_audio_event_drives_speaking():
    bridge, gw, now = make()
    bridge.on_device_event({"v": 1, "ev": "audio", "mic": True, "spk": True})
    assert bridge.snapshot().state == "speaking"
    bridge.on_device_event({"v": 1, "ev": "audio", "mic": True, "spk": False})
    now[0] += 1.1
    assert bridge.snapshot().state == "idle"


async def test_unknown_and_malformed_device_events_ignored():
    bridge, gw, _ = make()
    for ev in ({"v": 1, "ev": "dance"}, {"v": 1, "ev": "audio", "spk": "yes"}, {"v": 1}):
        bridge.on_device_event(ev)
    await settle()
    assert gw.calls == [] and bridge.snapshot().state == "idle"


async def test_gateway_restart_shows_error_then_recovers():
    bridge, gw, _ = make()
    bridge.on_gateway_event("message.start", {})
    bridge.on_gateway_status(False)
    assert bridge.snapshot().state == "error" and bridge.snapshot().last == "нет связи с Hermes"
    bridge.on_gateway_status(True)
    assert bridge.snapshot().state == "working"


async def test_session_switch_resets_screen():
    bridge, gw, _ = make()
    bridge.on_gateway_event("message.start", {})
    bridge.on_gateway_event("tool.start", {"tool_id": "a", "name": "terminal", "preview": "ls"})
    bridge.on_session("first")
    assert bridge.snapshot().feed != []          # первое подключение не стирает уже пришедшее
    bridge.on_session("second")
    assert bridge.snapshot().feed == [] and bridge.snapshot().state == "idle"


async def test_device_unplug_then_replug_keeps_running():
    bridge, gw, now = make()
    ports = []

    class Port:
        def __init__(self):
            self.written, self.dead, self.in_waiting = [], False, 0

        def read(self, n):
            return b""

        def write(self, data):
            if self.dead:
                raise serial.SerialException("unplugged")
            self.written.append(data)

        def close(self):
            pass

    def open_port(name):
        ports.append(Port())
        return ports[-1]

    link = DeviceLink(bridge.snapshot, bridge.on_device_event, find_port=lambda: "COM7", open_port=open_port)
    link.poll(0.0)
    bridge.on_gateway_event("message.start", {})
    ports[0].dead = True
    link.poll(0.1)
    link.poll(1.5)
    assert len(ports) == 2 and b'"state":"working"' in ports[1].written[0]


async def test_supervise_restarts_failed_job_and_logs(caplog):
    calls, sleeps = [], []

    async def job():
        calls.append(1)
        if len(calls) < 3:
            raise RuntimeError("boom")
        await asyncio.sleep(10)

    async def fake_sleep(seconds):
        sleeps.append(seconds)
        await asyncio.sleep(0)

    task = asyncio.create_task(supervise("device", job, sleep=fake_sleep))
    for _ in range(60):
        await asyncio.sleep(0)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert len(calls) == 3 and sleeps[:2] == [2, 4]
    assert "device" in caplog.text and "boom" in caplog.text


async def test_supervise_lets_cancellation_through():
    async def job():
        await asyncio.sleep(10)

    task = asyncio.create_task(supervise("x", job))
    await asyncio.sleep(0)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert task.cancelled()


# ---- «Эй, Гермес» и отправка распознанного текста ---------------------------------------
async def test_wake_phrase_starts_recording_and_shows_listening():
    bridge, gw, _ = make()
    bridge.on_phrase("wake")
    await settle()
    assert gw.calls == ["record"] and bridge.snapshot().state == "listening"


async def test_stop_phrase_name_interrupts():
    bridge, gw, _ = make()
    bridge.on_phrase("stop")
    await settle()
    assert gw.calls == ["interrupt"]


async def test_transcript_of_own_recording_is_submitted_once():
    bridge, gw, _ = make()
    bridge.on_phrase("wake")
    await settle()
    bridge.on_gateway_event("voice.transcript", {"text": " открой почту "})
    bridge.on_gateway_event("voice.transcript", {"text": "ещё раз"})      # второй текст без новой записи - не наш
    await settle()
    assert gw.calls == ["record", ("submit", "открой почту")]


async def test_transcript_without_own_recording_is_ignored():
    bridge, gw, _ = make()
    bridge.on_gateway_event("voice.transcript", {"text": "чужая запись"})
    await settle()
    assert gw.calls == []


async def test_empty_stop_and_silent_transcripts_are_not_submitted():
    for payload in ({"text": "  "}, {"text": "стоп", "stop_phrase": True}, {"no_speech_limit": True}):
        bridge, gw, _ = make()
        bridge.on_device_event({"v": 1, "ev": "tap"})
        await settle()
        bridge.on_gateway_event("voice.transcript", payload)
        await settle()
        assert gw.calls == ["record"], payload


async def test_late_transcript_after_wait_window_is_ignored():
    bridge, gw, now = make()
    bridge.on_phrase("wake")
    await settle()
    now[0] += 181
    bridge.on_gateway_event("voice.transcript", {"text": "поздно"})
    await settle()
    assert gw.calls == ["record"]


async def test_second_wake_while_recording_is_ignored():
    bridge, gw, _ = make()
    bridge.on_phrase("wake")
    await settle()
    bridge.on_phrase("wake")
    await settle()
    assert gw.calls == ["record"]


async def test_busy_mic_shows_hint_and_allows_retry():
    bridge, gw, _ = make(record=BUSY)
    bridge.on_phrase("wake")
    await settle()
    assert "ухо" in bridge.snapshot().last
    bridge.on_phrase("wake")
    await settle()
    assert gw.calls == ["record", "record"]                      # после отказа можно звать снова



def test_snapshot_lists_sessions_focus_first_with_actions():
    clock = [100.0]
    b = Bridge(FakeGateway(), clock=lambda: clock[0])
    b.on_session("a")
    b.on_listing([{"id": "b", "title": "Обзор Hetzner", "status": "working"}, {"id": "a", "title": ""},
                  {"id": "c", "title": "Вопрос от Йонатана", "status": "idle"}])
    b.on_gateway_event("message.start", {"display_text": "почини экран"})
    b.on_gateway_event("tool.start", {"tool_id": "1", "name": "patch", "context": "ui.c"})
    b.on_other_event("b", "tool.start", {"tool_id": "x", "name": "web_search", "context": "AX41"})
    snap = b.snapshot()
    assert snap.title == "почини экран"                       # без названия - первое задание
    assert [(r.title, r.state, r.act, r.step, r.sel) for r in snap.sess] == [
        ("почини экран", "working", "Правлю файл", 1, True),
        ("Обзор Hetzner", "working", "Ищу в сети", 1, False),
        ("Вопрос от Йонатана", "idle", "ждёт", 0, False)]
    assert snap.feed[-1].tool == "Правлю файл" and snap.feed[-1].text == "ui.c"


def test_focus_switch_keeps_watched_session_state():
    b = Bridge(FakeGateway(), clock=lambda: 100.0)
    b.on_session("a")
    b.on_other_event("b", "tool.start", {"tool_id": "x", "name": "terminal"})
    b.on_session("b")                                         # фокус ушёл на «b»: её шаги не теряются
    assert b.reducer.snapshot(100.0).step == 1
    assert "a" in b.others



def test_swipe_cycles_theme_and_saves_choice():
    saved = []
    b = Bridge(FakeGateway(), clock=lambda: 100.0)
    b.on_theme = saved.append
    assert b.snapshot().theme == "orb"
    b.on_device_event({"v": 1, "ev": "swipe", "dir": "right"})
    assert b.snapshot().theme == "list" and saved == ["list"]
    b.on_device_event({"v": 1, "ev": "swipe", "dir": "left"})
    b.on_device_event({"v": 1, "ev": "swipe", "dir": "left"})
    assert b.theme == "list" and saved == ["list", "orb", "list"]       # по кругу в обе стороны


def ask_payload(pid="p1", generation=2, timeout=60):
    return {"kind": "approval", "prompt_id": pid, "execution_generation": generation, "command": "rm -rf build",
            "description": "recursive delete", "choices": ["once", "session", "always", "deny"], "timeout_s": timeout}


class FakeChime:
    def __init__(self):
        self.rings = []

    def attention(self, sid):
        self.rings.append(("ask", sid))

    def turn_done(self, sid):
        self.rings.append(("done", sid))


async def test_approval_request_shows_card_and_settled_hides_it():
    bridge, gw, _ = make()
    bridge.on_session("s")
    bridge.on_gateway_event("approval.request", ask_payload())
    ask = bridge.snapshot().ask
    assert ask.id == "p1" and ask.text == "rm -rf build" and [c.key for c in ask.choices] == ["once", "deny"]
    bridge.on_gateway_event("approval.settled", {"prompt_id": "p1", "execution_generation": 2})
    assert bridge.snapshot().ask is None


async def test_choose_answers_with_request_generation_and_hides_card():
    bridge, gw, _ = make()
    bridge.on_session("s")
    bridge.on_gateway_event("approval.request", ask_payload(generation=4))
    bridge.on_device_event({"v": 1, "ev": "choose", "id": "p1", "choice": "deny"})
    await settle()
    assert gw.calls == [("respond", "s", "p1", 4, "approval", "deny")]
    assert bridge.snapshot().ask is None


async def test_stale_or_foreign_choose_is_ignored():
    bridge, gw, _ = make()
    bridge.on_session("s")
    bridge.on_gateway_event("approval.request", ask_payload())
    for ev in ({"id": "old", "choice": "once"}, {"id": "p1", "choice": "always"}, {"id": "p1"}):
        bridge.on_device_event({"v": 1, "ev": "choose", **ev})
    await settle()
    assert gw.calls == [] and bridge.snapshot().ask.id == "p1"


async def test_double_tap_sends_one_answer():
    bridge, gw, _ = make()
    bridge.on_session("s")
    bridge.on_gateway_event("approval.request", ask_payload())
    bridge.on_device_event({"v": 1, "ev": "choose", "id": "p1", "choice": "once"})
    bridge.on_device_event({"v": 1, "ev": "choose", "id": "p1", "choice": "deny"})
    await settle()
    assert [c for c in gw.calls if c[0] == "respond"] == [("respond", "s", "p1", 2, "approval", "once")]


async def test_refused_answer_keeps_card_and_shows_hint():
    bridge, gw, _ = make()
    gw.respond_status = "failed"
    bridge.on_session("s")
    bridge.on_gateway_event("approval.request", ask_payload())
    bridge.on_device_event({"v": 1, "ev": "choose", "id": "p1", "choice": "once"})
    await settle()
    snap = bridge.snapshot()
    assert snap.ask.id == "p1" and snap.last == "ответ не принят"
    bridge.on_device_event({"v": 1, "ev": "choose", "id": "p1", "choice": "once"})     # можно повторить
    await settle()
    assert len([c for c in gw.calls if c[0] == "respond"]) == 2


async def test_card_expires_after_timeout_without_settled():
    bridge, gw, now = make()
    bridge.on_session("s")
    bridge.on_gateway_event("approval.request", ask_payload(timeout=60))
    now[0] += 61
    assert bridge.snapshot().ask is not None
    now[0] += 2
    assert bridge.snapshot().ask is None


async def test_turn_end_and_gateway_loss_clear_cards():
    bridge, gw, _ = make()
    bridge.on_session("s")
    bridge.on_gateway_event("approval.request", ask_payload())
    bridge.on_gateway_event("message.complete", {"text": "", "status": "interrupted"})
    assert bridge.snapshot().ask is None
    bridge.on_gateway_event("approval.request", ask_payload("p2"))
    bridge.on_gateway_status(False)
    assert bridge.snapshot().ask is None and bridge.snapshot().state == "error"


async def test_request_from_other_session_takes_the_screen_and_answers_there():
    bridge, gw, _ = make()
    bridge.on_listing([{"id": "focus", "title": "Фокус"}, {"id": "other", "title": "Другая"}])
    bridge.on_session("focus")
    bridge.on_other_event("other", "approval.request", ask_payload("q", generation=9))
    snap = bridge.snapshot()
    assert snap.ask.id == "q" and snap.title == "Другая"
    assert [(r.title, r.sel) for r in snap.sess] == [("Другая", True), ("Фокус", False)]
    bridge.on_device_event({"v": 1, "ev": "choose", "id": "q", "choice": "once"})
    await settle()
    assert gw.calls == [("respond", "other", "q", 9, "approval", "once")]
    assert bridge.snapshot().title == "Фокус"                         # ответили - экран вернулся к фокусу


async def test_oldest_request_first_and_chime_once_per_request():
    bridge, gw, _ = make()
    bridge.chime = FakeChime()
    bridge.on_listing([{"id": "a"}, {"id": "b"}])
    bridge.on_session("a")
    bridge.on_other_event("b", "approval.request", ask_payload("first"))
    bridge.on_gateway_event("approval.request", ask_payload("second"))
    bridge.on_gateway_event("approval.request", ask_payload("second"))      # повтор (session.resume)
    assert bridge.snapshot().ask.id == "first"
    assert bridge.chime.rings == [("ask", "b"), ("ask", "a")]
    bridge.on_other_event("b", "approval.settled", {"prompt_id": "first"})
    assert bridge.snapshot().ask.id == "second"


async def test_session_leaving_list_drops_its_cards():
    bridge, gw, _ = make()
    bridge.on_listing([{"id": "a"}, {"id": "b"}])
    bridge.on_session("a")
    bridge.on_other_event("b", "approval.request", ask_payload("q"))
    bridge.on_listing([{"id": "a"}])
    assert bridge.snapshot().ask is None


async def test_card_goes_to_device_line():
    bridge, gw, _ = make()
    bridge.on_session("s")
    bridge.on_gateway_event("approval.request", ask_payload())
    line = bridge.snapshot().to_line()
    assert b'"ask":{"id":"p1","kind":"approval"' in line and len(line) <= 3072
