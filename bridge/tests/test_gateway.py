import asyncio
from contextlib import asynccontextmanager

from hermes_desk.gateway import (BUSY, FAILED, GONE, NO_SESSION, RECORDING, RESOLVED, VOICE_OFF, Gateway,
                                 choose_session)


def sess(sid, last_active, source="local", status="idle"):
    return {"id": sid, "last_active": last_active, "source": source, "status": status}


def event(kind, sid, payload=None, generation=None):
    params = {"type": kind, "session_id": sid, "payload": payload or {}}
    if generation is not None:
        params["execution_generation"] = generation
    return {"jsonrpc": "2.0", "method": "event", "params": params}


class FakeClient:
    def __init__(self, sessions, resume_running=False, fail=(), generation=None, replies=None):
        self.sessions = sessions
        self.replies = dict(replies or {})       # method -> готовый ответ или исключение
        self.generation = generation
        self.resume_running = resume_running
        self.fail = set(fail)
        self.calls = []
        self.events = asyncio.Queue()

    async def rpc(self, method, **params):
        self.calls.append((method, params))
        if method in self.fail:
            raise ValueError("request_failed")
        if method in self.replies:
            reply = self.replies[method]
            if isinstance(reply, list):             # список: ответы по очереди, последний повторяется
                reply = reply.pop(0) if len(reply) > 1 else reply[0]
            if isinstance(reply, Exception):
                raise reply
            return reply
        if method == "session.active_list":
            return {"sessions": list(self.sessions)}
        if method == "session.resume":
            reply = {"session_id": params["session_id"], "running": self.resume_running, "messages": []}
            if self.generation is not None:
                reply["execution_generation"] = self.generation
            return reply
        return {}

    def methods(self):
        return [m for m, _ in self.calls]


class Rig:
    def __init__(self, clients):
        self.clients = list(clients)      # по одному на подключение; Exception = подключение не удалось
        self.connects = 0
        self.events, self.statuses, self.sessions, self.sleeps = [], [], [], []
        self.gw = Gateway(lambda kind, payload: self.events.append((kind, payload)), self.statuses.append,
                          on_session=self.sessions.append, connect=self.connect, sleep=self.sleep)

    @asynccontextmanager
    async def connect(self):
        self.connects += 1
        item = self.clients.pop(0) if self.clients else ConnectionError("no gateway")
        if isinstance(item, Exception):
            raise item
        yield item

    async def sleep(self, seconds):
        self.sleeps.append(seconds)
        await asyncio.sleep(0)

    async def run_until(self, cond, spins=3000):
        task = asyncio.create_task(self.gw.run())
        try:
            for _ in range(spins):
                if cond():
                    return True
                await asyncio.sleep(0)
            return cond()
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


def test_choose_prefers_most_recent_non_api_session():
    listing = [sess("a", 10), sess("b", 30), sess("api", 99, source="api_server")]
    assert choose_session(listing) == "b"
    assert choose_session([sess("api", 99, source="api_server")]) is None
    assert choose_session([]) is None


def test_choose_prefers_running_session():
    assert choose_session([sess("a", 50), sess("b", 10, status="running")]) == "b"


async def test_attaches_to_most_recent_session():
    client = FakeClient([sess("old", 10), sess("new", 20)])
    rig = Rig([client])
    assert await rig.run_until(lambda: rig.gw.session_id == "new")
    assert ("session.resume", {"session_id": "new"}) in client.calls
    assert rig.statuses[0] is True and rig.sessions == ["new"]


async def test_forwards_events_of_attached_session_only():
    client = FakeClient([sess("mine", 20), sess("other", 10)])
    rig = Rig([client])
    await rig.run_until(lambda: rig.gw.session_id == "mine")
    rig2 = Rig([client])
    client.events.put_nowait(event("tool.start", "other", {"name": "x"}))
    client.events.put_nowait(event("tool.start", "mine", {"name": "terminal"}))
    client.events.put_nowait(event("voice.partial", "", {"text": "привет"}))
    client.events.put_nowait(event("platforms.changed", "", {}))
    client.events.put_nowait({"jsonrpc": "2.0", "method": "something.else"})
    assert await rig2.run_until(lambda: len(rig2.events) >= 2)
    assert rig2.events == [("tool.start", {"name": "terminal"}), ("voice.partial", {"text": "привет"})]


async def test_switches_when_active_session_changes():
    client = FakeClient([sess("a", 10)])
    rig = Rig([client])

    def cond():
        if rig.gw.session_id == "a" and len(client.sessions) == 1:
            client.sessions.append(sess("b", 99))
        return rig.gw.session_id == "b"

    assert await rig.run_until(cond)
    assert rig.sessions == ["a", "b"]


async def test_running_session_on_attach_reports_turn_in_progress():
    rig = Rig([FakeClient([sess("a", 10)], resume_running=True)])
    assert await rig.run_until(lambda: bool(rig.events))
    assert rig.events[0] == ("bridge.sync", {"running": True})


async def test_backoff_on_disconnect():
    rig = Rig([])                                # шлюз недоступен всё время
    await rig.run_until(lambda: len(rig.sleeps) >= 8)
    assert rig.sleeps[:8] == [1, 2, 4, 8, 16, 30, 30, 30]
    assert rig.statuses and not any(rig.statuses)


async def test_recovers_after_gateway_restart():
    first, second = FakeClient([sess("a", 10)]), FakeClient([sess("a", 10)])
    rig = Rig([first, second])

    def cond():
        if rig.gw.session_id == "a" and rig.connects == 1 and first.events.empty():
            first.events.put_nowait(ConnectionError("gateway restarted"))
        return rig.connects >= 2 and rig.statuses[-1] is True and len(rig.statuses) >= 3

    assert await rig.run_until(cond)
    assert rig.statuses[:3] == [True, False, True]
    assert 1 in rig.sleeps                       # после успешного подключения пауза снова начинается с 1 с
    assert ("bridge.sync", {"running": False}) in rig.events     # возврат к той же сессии сверяет ход


async def test_interrupt_and_record_send_expected_calls():
    client = FakeClient([sess("a", 10)])
    rig = Rig([client])
    task = asyncio.create_task(rig.gw.run())
    for _ in range(200):
        await asyncio.sleep(0)
    assert await rig.gw.interrupt() is True
    assert await rig.gw.record() == RECORDING
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert ("session.interrupt", {"session_id": "a"}) in client.calls
    assert ("voice.record", {"session_id": "a", "action": "start"}) in client.calls


async def test_interrupt_carries_execution_generation_from_resume():
    # Шлюз Hermes отвечает stale_generation на session.interrupt без актуального execution_generation
    client = FakeClient([sess("a", 10)], generation=4)
    rig = Rig([client])
    task = asyncio.create_task(rig.gw.run())
    for _ in range(200):
        await asyncio.sleep(0)
    assert await rig.gw.interrupt() is True
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert ("session.interrupt", {"session_id": "a", "execution_generation": 4}) in client.calls


async def test_interrupt_uses_generation_from_latest_session_event():
    client = FakeClient([sess("a", 10)], generation=4)
    rig = Rig([client])
    task = asyncio.create_task(rig.gw.run())
    for _ in range(200):
        await asyncio.sleep(0)
    client.events.put_nowait(event("message.start", "a", generation=7))
    client.events.put_nowait(event("message.start", "other", generation=99))   # чужая сессия не в счёт
    for _ in range(200):
        await asyncio.sleep(0)
    assert await rig.gw.interrupt() is True
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert ("session.interrupt", {"session_id": "a", "execution_generation": 7}) in client.calls


async def test_control_calls_fail_softly():
    client = FakeClient([sess("a", 10)], fail=("voice.record", "session.interrupt"))
    rig = Rig([client])
    task = asyncio.create_task(rig.gw.run())
    for _ in range(200):
        await asyncio.sleep(0)
    assert await rig.gw.record() == FAILED and await rig.gw.interrupt() is False
    assert not task.done()                       # отказ шлюза не роняет мост
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


async def test_control_without_session_is_noop():
    gw = Gateway(lambda *a: None, lambda ok: None)
    assert await gw.interrupt() is False and await gw.record() == NO_SESSION and await gw.submit("x") is False


async def test_never_creates_session():
    client = FakeClient([sess("a", 10)])
    rig = Rig([client])
    await rig.run_until(lambda: len(client.calls) > 6)
    assert set(client.methods()) <= {"session.active_list", "session.resume"}


async def test_no_sessions_keeps_polling_without_error():
    client = FakeClient([])
    rig = Rig([client])
    await rig.run_until(lambda: client.methods().count("session.active_list") >= 3)
    assert rig.gw.session_id is None and rig.statuses == [True]


async def test_backoff_keeps_growing_when_session_rpcs_fail():
    clients = [FakeClient([sess("a", 1)], fail=("session.active_list",)) for _ in range(8)]
    rig = Rig(clients)
    await rig.run_until(lambda: len(rig.sleeps) >= 5)
    assert rig.sleeps[:5] == [1, 2, 4, 8, 16]
    assert not any(rig.statuses)                 # экран не мигает «ошибка / норма» на каждом цикле


def test_choose_survives_odd_last_active():
    listing = [sess("a", "yesterday"), sess("b", 5), sess("c", None)]
    assert choose_session(listing) == "b"


class RpcError(Exception):
    def __init__(self, message, code):
        super().__init__(message)
        self.code = code


async def _attached(client):
    rig = Rig([client])
    task = asyncio.create_task(rig.gw.run())
    for _ in range(200):
        await asyncio.sleep(0)
    return rig, task


async def _done(task):
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


async def test_record_reports_voice_off_on_4015():
    client = FakeClient([sess("a", 10)], replies={"voice.record": RpcError("voice mode is off", 4015)})
    rig, task = await _attached(client)
    assert await rig.gw.record() == VOICE_OFF          # /voice on не помог - честно сообщаем
    await _done(task)


async def test_record_turns_voice_on_and_retries():
    client = FakeClient([sess("a", 10)], replies={"voice.record": [RpcError("voice mode is off", 4015), {"status": "recording"}]})
    rig, task = await _attached(client)
    assert await rig.gw.record() == RECORDING
    assert ("slash.exec", {"session_id": "a", "command": "/voice on"}) in client.calls
    assert client.methods()[-3:] == ["voice.record", "slash.exec", "voice.record"]
    await _done(task)


def test_choose_prefers_working_session():
    listing = [sess("a", 5) | {"status": "working"}, sess("b", 50) | {"status": "idle"}]
    assert choose_session(listing) == "a"


async def test_record_reports_busy_when_wake_owns_mic():
    # Hermes отвечает {"status": "busy", "reason": "wake_owned"}, пока ухо Desktop держит микрофон
    client = FakeClient([sess("a", 10)], replies={"voice.record": {"status": "busy", "reason": "wake_owned"}})
    rig, task = await _attached(client)
    assert await rig.gw.record() == BUSY
    await _done(task)


async def test_submit_sends_voice_turn_to_attached_session():
    client = FakeClient([sess("a", 10)])
    rig, task = await _attached(client)
    assert await rig.gw.submit("открой почту") is True
    await _done(task)
    sent = [p for m, p in client.calls if m == "prompt.submit"]
    assert len(sent) == 1 and sent[0]["text"] == "открой почту" and sent[0]["voice_turn"] is True
    assert sent[0]["submission_id"].startswith("hermes-desk-")      # без него владелец сессии отвечает invalid_params


async def test_submit_ids_are_unique():
    client = FakeClient([sess("a", 10)])
    rig, task = await _attached(client)
    await rig.gw.submit("раз")
    await rig.gw.submit("два")
    await _done(task)
    ids = [p["submission_id"] for m, p in client.calls if m == "prompt.submit"]
    assert len(set(ids)) == 2


async def test_submit_resubscribes_and_retries_same_id_on_permission_denied():
    client = FakeClient([sess("a", 10)], replies={"prompt.submit": [RpcError("permission_denied", 4001), {"status": "started"}]})
    rig, task = await _attached(client)
    assert await rig.gw.submit("привет") is True
    await _done(task)
    seq = [m for m in client.methods() if m in ("prompt.submit", "session.resume")]
    first = seq.index("prompt.submit")
    ids = [p["submission_id"] for m, p in client.calls if m == "prompt.submit"]
    assert seq[first:first + 3] == ["prompt.submit", "session.resume", "prompt.submit"] and ids[0] == ids[1]


async def test_submit_gives_up_on_invalid_params():
    client = FakeClient([sess("a", 10)], replies={"prompt.submit": RpcError("invalid_params", 4001)})
    rig, task = await _attached(client)
    assert await rig.gw.submit("x") is False
    await _done(task)
    assert client.methods().count("prompt.submit") == 1


async def test_watches_other_visible_sessions_and_routes_their_events():
    client = FakeClient([sess("a", 30), sess("b", 20), sess("c", 10), sess("api", 99, source="api_server")])
    others, listings = [], []
    rig = Rig([client])
    rig.gw.on_other = lambda sid, kind, payload: others.append((sid, kind))
    rig.gw.on_listing = listings.append
    task = asyncio.create_task(rig.gw.run())
    for _ in range(300):
        await asyncio.sleep(0)
    resumed = [p["session_id"] for m, p in client.calls if m == "session.resume"]
    assert resumed[0] == "a" and sorted(resumed) == ["a", "b", "c"]      # фокус первым, api_server не трогаем
    assert [r["id"] for r in listings[-1]] == ["a", "b", "c"]
    await client.events.put(event("tool.start", "b", {"name": "read_file"}))
    await client.events.put(event("tool.start", "a", {"name": "terminal"}))
    for _ in range(100):
        await asyncio.sleep(0)
    assert ("b", "tool.start") in others and ("a", "tool.start") not in others
    assert ("tool.start", {"name": "terminal"}) in rig.events                  # события фокуса идут как раньше
    await _done(task)


async def test_without_on_other_only_focus_is_resumed():
    client = FakeClient([sess("a", 30), sess("b", 20)])
    rig = Rig([client])
    await rig.run_until(lambda: client.methods().count("session.active_list") >= 3)
    assert [p["session_id"] for m, p in client.calls if m == "session.resume"] == ["a"]


def test_first_prompt_from_resume_history():
    from hermes_desk.gateway import first_prompt
    assert first_prompt({"messages": [{"role": "assistant", "content": "x"}, {"role": "user", "content": " почини экран "}]}) == "почини экран"
    assert first_prompt({"messages": []}) == "" and first_prompt(None) == ""


def prompt(pid="p1", generation=5, kind="approval"):
    return {"kind": kind, "prompt_id": pid, "execution_generation": generation, "command": "rm x",
            "description": "d", "choices": ["once", "deny"], "timeout_s": 60}


async def attached(client):
    rig = Rig([client])
    task = asyncio.create_task(rig.gw.run())
    for _ in range(200):
        if rig.gw.session_id:
            break
        await asyncio.sleep(0)
    return rig, task


async def stop(task):
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


async def test_respond_approval_sends_exact_keys():
    client = FakeClient([sess("s", 10)], replies={"approval.respond": {"status": "resolved", "prompt_id": "p1"}})
    rig, task = await attached(client)
    assert await rig.gw.respond("s", "p1", 2, "approval", "deny") == RESOLVED
    await stop(task)
    assert ("approval.respond", {"session_id": "s", "execution_generation": 2, "prompt_id": "p1", "choice": "deny"}) \
        in client.calls


async def test_respond_clarify_uses_answer():
    client = FakeClient([sess("s", 10)], replies={"clarify.respond": {"status": "already_resolved", "prompt_id": "c"}})
    rig, task = await attached(client)
    assert await rig.gw.respond("s", "c", 3, "clarify", "да") == GONE          # уже ответили в Desktop
    await stop(task)
    assert ("clarify.respond", {"session_id": "s", "execution_generation": 3, "prompt_id": "c", "answer": "да"}) \
        in client.calls


async def test_respond_stale_generation_resubscribes_and_retries_with_prompt_generation():
    client = FakeClient([sess("s", 10)], replies={
        "approval.respond": [ValueError("stale_generation"), {"status": "resolved", "prompt_id": "p1"}],
        "session.resume": {"session_id": "s", "running": True, "messages": [], "prompts": [prompt("p1", 7)]}})
    rig, task = await attached(client)
    assert await rig.gw.respond("s", "p1", 2, "approval", "once") == RESOLVED
    await stop(task)
    answers = [p for m, p in client.calls if m == "approval.respond"]
    assert [a["execution_generation"] for a in answers] == [2, 7]


async def test_respond_after_resume_without_prompt_is_gone():
    client = FakeClient([sess("s", 10)], replies={"approval.respond": ValueError("permission_denied")})
    rig, task = await attached(client)
    assert await rig.gw.respond("s", "p1", 2, "approval", "once") == GONE
    await stop(task)


async def test_respond_other_refusal_fails_without_retry():
    client = FakeClient([sess("s", 10)], replies={"approval.respond": ValueError("invalid_params")})
    rig, task = await attached(client)
    assert await rig.gw.respond("s", "p1", 2, "approval", "once") == FAILED
    await stop(task)
    assert [m for m, _ in client.calls].count("approval.respond") == 1


async def test_respond_without_connection_fails():
    rig = Rig([])
    assert await rig.gw.respond("s", "p1", 2, "approval", "once") == FAILED


async def test_resume_replays_open_prompts_for_focus_and_others():
    resume = {"session_id": "x", "running": True, "messages": [], "prompts": [prompt("p1"), {"kind": "secret"}]}
    client = FakeClient([sess("mine", 20), sess("other", 10)], replies={"session.resume": resume})
    rig = Rig([client])
    others = []
    rig.gw.on_other = lambda sid, kind, payload: others.append((sid, kind, payload))
    assert await rig.run_until(lambda: any(k == "approval.request" for _, k, _ in others))
    assert ("approval.request", prompt("p1")) in rig.events
    assert ("other", "approval.request", prompt("p1")) in others


def test_choose_counts_waiting_and_starting_as_busy():
    listing = [sess("asks", 10, status="waiting"), sess("fresh", 99)]
    assert choose_session(listing) == "asks"                  # ждёт человека: в фокусе, хоть и старее
    assert choose_session([sess("queued", 10, status="starting"), sess("fresh", 99)]) == "queued"
    assert choose_session([sess("work", 50, status="working"), sess("asks", 10, status="waiting")]) == "asks"


def test_choose_keeps_busy_focus_against_other_busy_session():
    a, b = sess("a", 10, status="working"), sess("b", 99, status="working")
    assert choose_session([a, b], current="a") == "a"          # не перескакивать между двумя идущими
    assert choose_session([a, b]) == "b"
    assert choose_session([a, sess("b", 99, status="waiting")], current="a") == "b"   # вопрос важнее
    assert choose_session([sess("a", 10, status="waiting"), b], current="a") == "a"
    assert choose_session([sess("a", 10), b], current="a") == "b"                    # фокус закончил ход
    assert choose_session([sess("a", 10), sess("b", 99)], current="a") == "b"        # оба простаивают: свежая
    assert choose_session([b], current="gone") == "b"


async def test_session_waiting_for_answer_does_not_lose_focus():
    """Регрессия 2026-12-02: пока ход ждёт ответа (status waiting), фокус уходил на простаивающую сессию
    с более свежим last_active и возвращался, когда ход продолжался."""
    client = FakeClient([sess("mine", 10, status="working"), sess("other", 99)])
    rig = Rig([client])
    flips = []

    def cond():
        if rig.gw.session_id == "mine" and not flips:
            client.sessions[0] = sess("mine", 10, status="waiting")
            flips.append(1)
        elif flips:
            flips.append(rig.gw.session_id)
        return client.methods().count("session.active_list") >= 6      # несколько опросов после «waiting»

    assert await rig.run_until(cond)
    assert set(flips[1:]) == {"mine"} and rig.sessions == ["mine"]   # фокус ни разу не ушёл
