import asyncio
from contextlib import asynccontextmanager

from hermes_desk.gateway import Gateway, choose_session


def sess(sid, last_active, source="local", status="idle"):
    return {"id": sid, "last_active": last_active, "source": source, "status": status}


def event(kind, sid, payload=None, generation=None):
    params = {"type": kind, "session_id": sid, "payload": payload or {}}
    if generation is not None:
        params["execution_generation"] = generation
    return {"jsonrpc": "2.0", "method": "event", "params": params}


class FakeClient:
    def __init__(self, sessions, resume_running=False, fail=(), generation=None):
        self.sessions = sessions
        self.generation = generation
        self.resume_running = resume_running
        self.fail = set(fail)
        self.calls = []
        self.events = asyncio.Queue()

    async def rpc(self, method, **params):
        self.calls.append((method, params))
        if method in self.fail:
            raise ValueError("request_failed")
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
    assert await rig.gw.record() is True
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
    assert await rig.gw.record() is False and await rig.gw.interrupt() is False
    assert not task.done()                       # отказ шлюза не роняет мост
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


async def test_control_without_session_is_noop():
    gw = Gateway(lambda *a: None, lambda ok: None)
    assert await gw.interrupt() is False and await gw.record() is False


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
