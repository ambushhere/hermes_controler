import json

import serial

from hermes_desk.link import DeviceLink
from hermes_desk.snapshot import Snapshot


class FakePort:
    def __init__(self):
        self.written = []
        self.incoming = b""
        self.fail_write = False
        self.closed = False

    @property
    def in_waiting(self):
        return len(self.incoming)

    def read(self, n):
        data, self.incoming = self.incoming[:n], self.incoming[n:]
        return data

    def write(self, data):
        if self.fail_write:
            raise serial.SerialException("device gone")
        self.written.append(data)
        return len(data)

    def close(self):
        self.closed = True


class Rig:
    def __init__(self, ports=("COM7",)):
        self.available = list(ports)
        self.opened = []
        self.events = []
        self.snapshot = Snapshot("idle")
        self.link = DeviceLink(lambda: self.snapshot, self.events.append,
                               find_port=lambda: self.available[0] if self.available else None,
                               open_port=self._open)

    def _open(self, name):
        port = FakePort()
        self.opened.append(port)
        return port

    @property
    def port(self):
        return self.opened[-1]


def test_sends_first_snapshot_immediately():
    rig = Rig()
    rig.link.poll(0.0)
    assert len(rig.port.written) == 1
    assert json.loads(rig.port.written[0])["state"] == "idle"


def test_heartbeat_every_two_seconds_without_changes():
    rig = Rig()
    t = 0.0
    while t <= 4.1:
        rig.link.poll(t)
        t += 0.05
    assert len(rig.port.written) == 3  # t=0, 2, 4


def test_sends_immediately_on_change():
    rig = Rig()
    rig.link.poll(0.0)
    rig.snapshot = Snapshot("working", step=1)
    rig.link.poll(0.1)
    assert len(rig.port.written) == 2
    assert json.loads(rig.port.written[1])["state"] == "working"


def test_parses_device_events():
    rig = Rig()
    rig.link.poll(0.0)
    rig.port.incoming = b'{"v":1,"ev":"tap"}\n{"v":1,"ev":"ho'
    rig.link.poll(0.1)
    rig.port.incoming = b'ld"}\n'
    rig.link.poll(0.2)
    assert rig.events == [{"v": 1, "ev": "tap"}, {"v": 1, "ev": "hold"}]


def test_garbage_line_ignored():
    rig = Rig()
    rig.link.poll(0.0)
    rig.port.incoming = b'\xff\xfe{oops\n[1,2]\n{"v":2,"ev":"tap"}\n{"v":1,"ev":"tap"}\n'
    rig.link.poll(0.1)
    assert rig.events == [{"v": 1, "ev": "tap"}]


def test_endless_line_does_not_grow_buffer():
    rig = Rig()
    rig.link.poll(0.0)
    rig.port.incoming = b"x" * 100_000
    rig.link.poll(0.1)
    assert len(rig.link._buffer) <= 4096
    rig.port.incoming = b'\n{"v":1,"ev":"tap"}\n'
    rig.link.poll(0.2)
    assert rig.events == [{"v": 1, "ev": "tap"}]


def test_reconnects_after_port_error():
    rig = Rig()
    rig.link.poll(0.0)
    first = rig.port
    first.fail_write = True
    rig.snapshot = Snapshot("working")
    rig.link.poll(0.1)          # write fails → port dropped
    assert first.closed and not rig.link.connected
    rig.link.poll(0.5)          # still inside the 1 s retry pause
    assert len(rig.opened) == 1
    rig.link.poll(1.2)          # reopened, full snapshot resent
    assert len(rig.opened) == 2 and rig.link.connected
    assert json.loads(rig.port.written[0])["state"] == "working"


def test_no_device_keeps_waiting():
    rig = Rig(ports=())
    for i in range(50):
        rig.link.poll(i * 0.5)
    assert rig.opened == [] and not rig.link.connected
    rig.available.append("COM9")
    rig.link.poll(30.0)
    assert rig.link.connected


def test_event_callback_error_does_not_kill_link():
    rig = Rig()
    rig.link.on_event = lambda ev: 1 / 0
    rig.link.poll(0.0)
    rig.port.incoming = b'{"v":1,"ev":"tap"}\n'
    rig.link.poll(0.1)
    assert rig.link.connected


# ---- поиск порта (на Windows pyserial не заполняет product) ----------------------
from types import SimpleNamespace

from hermes_desk import link


def info(**kw):
    return SimpleNamespace(device=kw.get("device", "COM7"), product=kw.get("product"),
                           description=kw.get("description", ""), vid=kw.get("vid"), pid=kw.get("pid"),
                           serial_number=kw.get("serial"))


def test_find_port_matches_vid_pid_and_serial_like_windows(monkeypatch):
    monkeypatch.setattr(link.list_ports, "comports", lambda: [
        info(device="COM1", description="Communications Port (COM1)"),
        info(device="COM3", description="USB Serial Device (COM3)", vid=0x303A, pid=0x4001, serial="HD0001")])
    assert link.find_port() == "COM3"


def test_find_port_matches_product_string(monkeypatch):
    monkeypatch.setattr(link.list_ports, "comports", lambda: [info(device="/dev/ttyACM0", product="Hermes Desk")])
    assert link.find_port() == "/dev/ttyACM0"


def test_find_port_ignores_other_devices(monkeypatch):
    monkeypatch.setattr(link.list_ports, "comports", lambda: [
        info(device="COM1", description="Communications Port (COM1)"),
        info(device="COM4", description="USB Serial Device", vid=0x303A, pid=0x1001, serial="AA:BB:CC"),
        info(device="COM5", description="USB Serial Device", vid=0x303A, pid=0x4001, serial="OTHER1")])
    assert link.find_port() is None
