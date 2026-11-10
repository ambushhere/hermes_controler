"""Установка моста: настройка Hermes (с копией конфига), модель стоп-фразы, автозапуск.

    python -m hermes_desk.install              установить
    python -m hermes_desk.install --uninstall  вернуть конфиг Hermes и убрать автозапуск

Код Hermes не изменяется: используются только `hermes config set` и копия config.yaml.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path
from typing import Callable

BACKUP_SUFFIX = ".hermes-desk.bak"
MODEL_NAME = "vosk-model-small-ru-0.22"
MODEL_URL = f"https://alphacephei.com/vosk/models/{MODEL_NAME}.zip"
STARTUP_NAME = "HermesDesk.vbs"

HERMES_SETTINGS = [
    ("wake_word.enabled", "true"),
    ("wake_word.surface", "gui"),
    ("wake_word.input_device", "Hermes Desk"),
    ("wake_word.start_new_session", "false"),
    ("tts.provider", "edge"),
    ("tts.edge.voice", "ru-RU-DmitryNeural"),
]


def data_dir() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "HermesDesk"


def model_dir() -> Path:
    return data_dir() / "models" / MODEL_NAME


def _hermes(args: list[str]) -> int:
    exe = shutil.which("hermes") or str(Path(os.environ.get("LOCALAPPDATA", "")) / "hermes" / "bin" / "hermes.exe")
    return subprocess.run([exe, *args], check=False).returncode


def configure_hermes(hermes_home: Path, run: Callable[[list[str]], int] = _hermes) -> None:
    config = Path(hermes_home) / "config.yaml"
    if not config.exists():
        raise FileNotFoundError(f"не найден конфиг Hermes: {config}")
    backup = config.with_name(config.name + BACKUP_SUFFIX)
    if not backup.exists():                       # копия делается один раз и хранит состояние ДО установки
        shutil.copy2(config, backup)
    for key, value in HERMES_SETTINGS:
        if run(["config", "set", key, value]) != 0:
            raise RuntimeError(f"hermes config set {key} завершился с ошибкой; конфиг можно вернуть: --uninstall")


def restore_hermes(hermes_home: Path) -> bool:
    config = Path(hermes_home) / "config.yaml"
    backup = config.with_name(config.name + BACKUP_SUFFIX)
    if not backup.exists():
        return False
    shutil.copy2(backup, config)
    backup.unlink()
    return True


def write_startup_script(startup_dir: Path, python: Path, bridge_dir: Path) -> Path:
    """Скрипт автозапуска: мост стартует вместе с Windows без окна консоли."""
    startup_dir = Path(startup_dir)
    startup_dir.mkdir(parents=True, exist_ok=True)
    path = startup_dir / STARTUP_NAME
    pythonw = python.with_name("pythonw.exe") if python.with_name("pythonw.exe").exists() else python
    path.write_text(
        'Set sh = CreateObject("WScript.Shell")\r\n'
        f'sh.CurrentDirectory = "{bridge_dir}"\r\n'
        f'sh.Run """{pythonw}"" -m hermes_desk.app", 0, False\r\n',
        encoding="utf-8")
    return path


def download_model(target: Path | None = None) -> Path:
    target = target or model_dir()
    if target.exists():
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    archive = target.parent / (MODEL_NAME + ".zip")
    print(f"Скачиваю модель распознавания стоп-фразы (~45 МБ): {MODEL_URL}")
    urllib.request.urlretrieve(MODEL_URL, archive)
    with zipfile.ZipFile(archive) as zf:
        zf.extractall(target.parent)
    archive.unlink()
    return target


def startup_dir() -> Path:
    return Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--uninstall", action="store_true")
    parser.add_argument("--no-model", action="store_true", help="не скачивать модель стоп-фразы")
    args = parser.parse_args()
    hermes_home = Path.home() / ".hermes"
    if args.uninstall:
        restored = restore_hermes(hermes_home)
        (startup_dir() / STARTUP_NAME).unlink(missing_ok=True)
        print("Конфиг Hermes возвращён." if restored else "Копии конфига нет — конфиг Hermes не менялся.")
        print("Автозапуск убран.")
        return
    configure_hermes(hermes_home)
    print("Hermes настроен: ключевая фраза слушает микрофон «Hermes Desk», разговор продолжается в открытой сессии.")
    if not args.no_model:
        download_model()
    script = write_startup_script(startup_dir(), Path(sys.executable), Path(__file__).resolve().parents[1])
    print(f"Автозапуск: {script}")
    print("\nОсталось вручную (один раз): Параметры Windows → Система → Звук → Микшер громкости →\n"
          "приложение Hermes → устройство вывода и ввода «Hermes Desk».")
    if sys.platform == "win32":
        os.startfile("ms-settings:apps-volume")  # noqa: S606 - открывает страницу настроек Windows


if __name__ == "__main__":
    main()
