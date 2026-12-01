"""Залить firmware/build на плату: ждёт загрузчик ESP32-S3 (303A:1001) и шьёт через esptool.

    ..\.venv\Scripts\python.exe tools\flash.py            (из bridge/)

Плату в загрузчик переводит человек: зажать RST на 2-3 секунды (мигает зелёный светодиод).
После прошивки выдернуть и снова вставить кабель, ничего не нажимая.
"""
import shutil
import subprocess
import sys
import time
from pathlib import Path

from serial.tools import list_ports

BUILD = Path(__file__).resolve().parents[2] / "firmware" / "build"
WAIT_S = int(sys.argv[1]) if len(sys.argv) > 1 else 180


def bootloader_port():
    for p in list_ports.comports():
        if p.vid == 0x303A and p.pid == 0x1001:
            return p.device
    return None


def main() -> int:
    esptool = shutil.which("esptool") or str(Path.home() / ".local" / "bin" / "esptool.exe")
    print(f"жду загрузчик (зажми RST на 2-3 с), до {WAIT_S} с…", flush=True)
    end = time.monotonic() + WAIT_S
    port = bootloader_port()
    while port is None and time.monotonic() < end:
        time.sleep(0.5)
        port = bootloader_port()
    if port is None:
        print("загрузчик не появился")
        return 2
    print("загрузчик на", port, flush=True)
    time.sleep(2)                     # Windows ещё ставит драйвер: сразу открыть порт не даёт (FileNotFoundError)
    cmd = [esptool, "--chip", "esp32s3", "--port", port, "--before", "no-reset", "--after", "no-reset",
           "write-flash", "--flash-mode", "dio", "--flash-size", "16MB", "--flash-freq", "80m",
           "0x0", str(BUILD / "bootloader" / "bootloader.bin"),
           "0x8000", str(BUILD / "partition_table" / "partition-table.bin"),
           "0x10000", str(BUILD / "hermes_desk.bin")]
    for attempt in range(8):          # порт может открыться не с первого раза
        port = bootloader_port() or port
        cmd[cmd.index("--port") + 1] = port
        code = subprocess.call(cmd)
        if code == 0:
            return 0
        print(f"не вышло (код {code}), повтор {attempt + 1}/8", flush=True)
        time.sleep(1.5)
    return code


if __name__ == "__main__":
    sys.exit(main())
