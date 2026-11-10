"""Последовательный порт к девайсу: найти, слать снимки, читать события, переподключаться."""
from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Callable

import serial
from serial.tools import list_ports

from .snapshot import Snapshot

log = logging.getLogger(__name__)

PRODUCT = "Hermes Desk"
HEARTBEAT_S = 2.0
RETRY_S = 1.0
BUFFER_MAX = 4096


VID, PID, SERIAL = 0x303A, 0x4001, "HD0001"     # те же значения задаёт прошивка (sdkconfig.defaults)


def _is_ours(info) -> bool:
    # На Windows pyserial не заполняет product, а description - имя драйвера ("USB Serial Device"),
    # поэтому надёжнее всего серийный номер из прошивки; VID/PID годятся, только если серийника нет.
    if PRODUCT.lower() in f"{info.product or ''} {info.description or ''}".lower():
        return True
    serial_number = info.serial_number or ""
    if serial_number:
        return serial_number == SERIAL
    return (info.vid, info.pid) == (VID, PID)


def find_port() -> str | None:
    """Имя порта девайса Hermes Desk или None."""
    for info in list_ports.comports():
        if _is_ours(info):
            return info.device
    return None


def _open(name: str):
    return serial.Serial(name, 115200, timeout=0, write_timeout=1)


class DeviceLink:
    def __init__(self, get_snapshot: Callable[[], Snapshot], on_event: Callable[[dict], None],
                 find_port: Callable[[], str | None] = find_port, open_port: Callable[[str], object] = _open):
        self.get_snapshot = get_snapshot
        self.on_event = on_event
        self._find_port = find_port
        self._open_port = open_port
        self._port = None
        self._buffer = b""
        self._skipping = False      # внутри слишком длинной строки: ждём её конца
        self._last_line: bytes | None = None
        self._last_sent = 0.0
        self._retry_at = 0.0

    @property
    def connected(self) -> bool:
        return self._port is not None

    def poll(self, now: float) -> None:
        """Один неблокирующий шаг. Вызывается часто (раз в ~50 мс)."""
        if self._port is None:
            if now < self._retry_at:
                return
            self._connect(now)
            if self._port is None:
                return
        try:
            self._read()
            self._send(now)
        except (serial.SerialException, OSError) as exc:
            log.warning("device link lost: %s", exc)
            self._drop(now)

    def _connect(self, now: float) -> None:
        self._retry_at = now + RETRY_S
        try:
            name = self._find_port()
            if name is None:
                return
            self._port = self._open_port(name)
        except (serial.SerialException, OSError) as exc:
            log.info("cannot open device port: %s", exc)
            self._port = None
            return
        self._buffer, self._skipping, self._last_line = b"", False, None
        log.info("device connected on %s", name)

    def _drop(self, now: float) -> None:
        try:
            self._port.close()
        except Exception:  # noqa: BLE001 - порт уже мёртв
            pass
        self._port = None
        self._retry_at = now + RETRY_S

    def _send(self, now: float) -> None:
        line = self.get_snapshot().to_line()
        if line != self._last_line or now - self._last_sent >= HEARTBEAT_S:
            self._port.write(line)
            self._last_line, self._last_sent = line, now

    def _read(self) -> None:
        waiting = self._port.in_waiting
        if not waiting:
            return
        self._buffer += self._port.read(waiting)
        while True:
            head, sep, tail = self._buffer.partition(b"\n")
            if not sep:
                if len(self._buffer) > BUFFER_MAX:      # строка без конца: выбросить и дождаться \n
                    self._buffer, self._skipping = b"", True
                return
            self._buffer = tail
            if self._skipping:
                self._skipping = False
                continue
            self._handle(head)

    def _handle(self, raw: bytes) -> None:
        try:
            event = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return
        if not isinstance(event, dict) or event.get("v") != 1 or not isinstance(event.get("ev"), str):
            return
        try:
            self.on_event(event)
        except Exception:  # noqa: BLE001 - ошибка обработчика не должна рвать связь
            log.exception("device event handler failed")

    async def run(self) -> None:
        while True:
            self.poll(time.monotonic())
            await asyncio.sleep(0.05)
