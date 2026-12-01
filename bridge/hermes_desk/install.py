"""Установка моста: настройка Hermes (с копией конфига), модель стоп-фразы, автозапуск.

    python -m hermes_desk.install              установить
    python -m hermes_desk.install --uninstall  вернуть конфиг Hermes и убрать автозапуск

Код Hermes не изменяется: используются только `hermes config set` и копия config.yaml.
"""
from __future__ import annotations

import argparse
import json
import logging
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
    # «Эй, Гермес» слушает мост (Vosk, русский). Встроенный wake word Hermes понимает только английское
    # «hey hermes» и, пока включён, держит микрофон: voice.record от моста получает busy (wake_owned).
    ("wake_word.enabled", "false"),
    ("tts.provider", "edge"),
    ("tts.edge.voice", "ru-RU-DmitryNeural"),
]


def data_dir() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "HermesDesk"


def model_dir() -> Path:
    return data_dir() / "models" / MODEL_NAME


def settings_path() -> Path:
    return data_dir() / "settings.json"


def load_settings(path: Path | None = None) -> dict:
    """Настройки моста, которые меняет пользователь (тема экрана). Нет файла или битый - пусто."""
    try:
        data = json.loads((path or settings_path()).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_settings(settings: dict, path: Path | None = None) -> None:
    path = path or settings_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(settings, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError as exc:                        # не записалось - тема просто не запомнится
        logging.getLogger(__name__).warning("settings not saved: %s", exc)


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


TASK_NAME = "HermesDesk"


def logon_task_script(python: Path, bridge_dir: Path) -> str:
    """PowerShell, регистрирующий задачу планировщика «при входе в систему».

    Мост запускается как `conhost.exe --headless python.exe -m hermes_desk.app`: у процесса есть консоль,
    но нет окна. Под pythonw.exe и под скриптом автозагрузки WScript (Run ..., 0 и 7) PortAudio получал
    `MME error 11` на любом микрофоне, а запуск из планировщика с консолью открывает его (проверено 2026-12-01)."""
    arg = f'--headless "{python}" -m hermes_desk.app'.replace("'", "''")
    return (
        f"$a = New-ScheduledTaskAction -Execute 'conhost.exe' -Argument '{arg}' -WorkingDirectory '{bridge_dir}'\n"
        "$t = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME\n"
        "$s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries "
        "-ExecutionTimeLimit ([TimeSpan]::Zero)\n"
        f"Register-ScheduledTask -TaskName '{TASK_NAME}' -Action $a -Trigger $t -Settings $s -Force | Out-Null\n")


def register_logon_task(python: Path, bridge_dir: Path, run=subprocess.run) -> None:
    run(["powershell", "-NoProfile", "-Command", logon_task_script(python, bridge_dir)], check=True)
    (startup_dir() / STARTUP_NAME).unlink(missing_ok=True)    # старый автозапуск через WScript: два моста делили бы COM-порт


def unregister_logon_task(run=subprocess.run) -> None:
    run(["powershell", "-NoProfile", "-Command",
         f"Unregister-ScheduledTask -TaskName '{TASK_NAME}' -Confirm:$false -ErrorAction SilentlyContinue"], check=False)
    (startup_dir() / STARTUP_NAME).unlink(missing_ok=True)


def download_model(target: Path | None = None) -> Path:
    target = target or model_dir()
    if target.exists():
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    archive = target.parent / (MODEL_NAME + ".zip")
    print(f"Скачиваю модель распознавания русских фраз (~45 МБ): {MODEL_URL}")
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
        unregister_logon_task()
        print("Конфиг Hermes возвращён." if restored else "Копии конфига нет — конфиг Hermes не менялся.")
        print("Автозапуск убран.")
        return
    configure_hermes(hermes_home)
    print("Hermes настроен: встроенный wake word выключен, «Эй, Гермес» слушает мост на микрофоне «Hermes Desk».")
    if not args.no_model:
        download_model()
    register_logon_task(Path(sys.executable), Path(__file__).resolve().parents[1])
    print(f"Автозапуск: задача планировщика «{TASK_NAME}» при входе в Windows")
    print("\nОсталось вручную (один раз): Параметры Windows → Система → Звук → Микшер громкости →\n"
          "приложение Hermes → устройство вывода и ввода «Hermes Desk».")
    if sys.platform == "win32":
        os.startfile("ms-settings:apps-volume")  # noqa: S606 - открывает страницу настроек Windows


if __name__ == "__main__":
    main()
