import asyncio

import serial

from hermes_desk.app import Bridge, supervise
from hermes_desk.link import DeviceLink


class FakeGateway:
    def __init__(self, record_ok=True, interrupt_ok=True):
        self.calls = []
        self.record_ok, self.interrupt_ok = record_ok, interrupt_ok

    async def record(self):
        self.calls.append("record")
        return self.record_ok

    async def interrupt(self):
        self.calls.append("interrupt")
        return self.interrupt_ok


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
    bridge, gw, _ = make(record_ok=False)
    bridge.on_device_event({"v": 1, "ev": "tap"})
    await settle()
    assert "/voice on" in bridge.snapshot().last        # Hermes отказывает (код 4015), пока голосовой режим выключен


async def test_hint_expires_after_four_seconds():
    bridge, gw, now = make(record_ok=False)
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
