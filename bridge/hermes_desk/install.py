"""Bridge setup: Hermes settings (with a config backup), voice phrase model, autostart.

    python -m hermes_desk.install [--lang en|ru]   install
    python -m hermes_desk.install --uninstall      restore the Hermes config and remove autostart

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
MODELS = {"ru": ("vosk-model-small-ru-0.22", 45), "en": ("vosk-model-small-en-us-0.15", 40)}   # (имя, МБ)
MODEL_URL = "https://alphacephei.com/vosk/models/{name}.zip"
STARTUP_NAME = "HermesDesk.vbs"

# «Эй, Гермес» слушает мост (Vosk). Встроенный wake word Hermes, пока включён, держит микрофон: voice.record от
# моста получает busy (wake_owned). Голос озвучки меняется только для русского: у английского свой по умолчанию.
HERMES_SETTINGS = {
    "ru": [("wake_word.enabled", "false"), ("tts.provider", "edge"), ("tts.edge.voice", "ru-RU-DmitryNeural")],
    "en": [("wake_word.enabled", "false")],
}


def data_dir() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "HermesDesk"


def model_dir(lang: str = "ru") -> Path:
    return data_dir() / "models" / MODELS.get(lang, MODELS["en"])[0]


def hermes_home() -> Path:
    """Папка Hermes: HERMES_HOME, иначе %LOCALAPPDATA%\\hermes (Windows), иначе ~/.hermes."""
    if os.environ.get("HERMES_HOME"):
        return Path(os.environ["HERMES_HOME"])
    local = Path(os.environ.get("LOCALAPPDATA", "")) / "hermes"
    if os.environ.get("LOCALAPPDATA") and (local / "config.yaml").exists():
        return local
    return Path.home() / ".hermes"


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


def configure_hermes(hermes_home: Path, run: Callable[[list[str]], int] = _hermes, lang: str = "ru") -> None:
    config = Path(hermes_home) / "config.yaml"
    if not config.exists():
        raise FileNotFoundError(f"Hermes config not found: {config}")
    backup = config.with_name(config.name + BACKUP_SUFFIX)
    if not backup.exists():                       # копия делается один раз и хранит состояние ДО установки
        shutil.copy2(config, backup)
    for key, value in HERMES_SETTINGS.get(lang, HERMES_SETTINGS["en"]):
        if run(["config", "set", key, value]) != 0:
            raise RuntimeError(f"hermes config set {key} failed; restore the config with --uninstall")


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


def download_model(target: Path | None = None, lang: str = "ru") -> Path:
    target = target or model_dir(lang)
    if target.exists():
        return target
    name, size = MODELS.get(lang, MODELS["en"])
    target.parent.mkdir(parents=True, exist_ok=True)
    archive = target.parent / (name + ".zip")
    url = MODEL_URL.format(name=name)
    print(f"Downloading the voice phrase model (~{size} MB): {url}")
    urllib.request.urlretrieve(url, archive)
    with zipfile.ZipFile(archive) as zf:
        zf.extractall(target.parent)
    archive.unlink()
    return target


def startup_dir() -> Path:
    return Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def main() -> None:
    from . import i18n

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--uninstall", action="store_true")
    parser.add_argument("--no-model", action="store_true", help="don't download the voice phrase model")
    parser.add_argument("--lang", choices=i18n.LANGS, help="screen and voice language; default: Windows display language")
    args = parser.parse_args()
    home = hermes_home()
    if args.uninstall:
        restored = restore_hermes(home)
        unregister_logon_task()
        print("Hermes config restored." if restored else "No backup found: the Hermes config was not changed.")
        print("Autostart removed.")
        return
    settings = load_settings()
    lang = i18n.resolve(args.lang, settings)
    save_settings({**settings, "lang": lang})
    configure_hermes(home, lang=lang)
    phrase = "«Эй, Гермес»" if lang == "ru" else '"Hey Hermes"'
    print(f"Hermes configured ({home}): built-in wake word off, the bridge listens for {phrase} on \"Hermes Desk\".")
    if not args.no_model:
        download_model(lang=lang)
    register_logon_task(Path(sys.executable), Path(__file__).resolve().parents[1])
    print(f"Autostart: Task Scheduler task \"{TASK_NAME}\" at Windows logon. Language: {lang}")
    print("\nOne manual step: Windows Settings -> System -> Sound -> Volume mixer ->\n"
          "Hermes app -> output and input device \"Hermes Desk\".")
    if sys.platform == "win32":
        os.startfile("ms-settings:apps-volume")  # noqa: S606 - открывает страницу настроек Windows


if __name__ == "__main__":
    main()
