"""Язык экрана: все строки, которые мост сам пишет на плату (подсказки, кнопки, статусы).

Свои постоянные надписи (заголовки состояний, подсказки) прошивка берёт из своей таблицы
(`firmware/main/hd_strings.c`) по полю `lang` снимка. Текст агента и пользователя (задание, команды, вопросы)
показывается как есть, на том языке, на каком написан.

Язык: `--lang` > `settings.json` > первый из «Предпочитаемых языков» Windows (русский -> `ru`, любой
другой -> `en`).
"""
from __future__ import annotations

import locale
import sys

LANGS = ("en", "ru")
DEFAULT = "en"

STRINGS: dict[str, dict[str, str]] = {
    "en": {
        # подсказки моста в строке `last` (на несколько секунд)
        "hint_voice_off": "voice off: /voice on",
        "hint_mic_busy": "mic busy: turn the ear off",
        "hint_no_record": "Hermes didn't start recording",
        "hint_respond_failed": "answer not accepted",
        # список сессий
        "untitled": "New session",
        "row_idle": "idle", "row_listening": "listening", "row_speaking": "speaking",
        "row_stopped": "stopped", "row_error": "error", "row_working": "working",
        # итог хода (`last`)
        "no_gateway": "no link to Hermes",
        "turn_done": "turn finished",
        "stopped_at": "at step {step} — {tool}",
        "interrupted": "interrupted",
        "error_prefix": "error: ",
        # карточка запроса
        "allow": "Allow", "deny": "Deny",
        "answer_in_desktop": "answer in Hermes Desktop",
        "allow_action": "Allow this action?",
        "agent_waits": "The agent is waiting for an answer",
    },
    "ru": {
        "hint_voice_off": "голос выкл: /voice on",
        "hint_mic_busy": "микрофон занят: выключи ухо",
        "hint_no_record": "Hermes не начал запись",
        "hint_respond_failed": "ответ не принят",
        "untitled": "Новая сессия",
        "row_idle": "ждёт", "row_listening": "слушает", "row_speaking": "говорит",
        "row_stopped": "прервано", "row_error": "ошибка", "row_working": "работаю",
        "no_gateway": "нет связи с Hermes",
        "turn_done": "ход завершён",
        "stopped_at": "на шаге {step} — {tool}",
        "interrupted": "прервано",
        "error_prefix": "ошибка: ",
        "allow": "Разрешить", "deny": "Нет",
        "answer_in_desktop": "ответь в Hermes Desktop",
        "allow_action": "Разрешить действие?",
        "agent_waits": "Агент ждёт ответа",
    },
}


def norm(lang) -> str:
    """`ru`, `ru-RU`, `Russian_Russia` -> `ru`; незнакомый - язык по умолчанию."""
    code = str(lang or "").strip().lower().replace("-", "_")
    if code.startswith(("ru", "russian")):
        return "ru"
    if code.startswith(("en", "english")):
        return "en"
    return DEFAULT


def tr(lang: str, key: str, **kw) -> str:
    text = STRINGS.get(lang, STRINGS[DEFAULT]).get(key) or STRINGS[DEFAULT][key]
    return text.format(**kw) if kw else text


def system_lang() -> str:
    """Первый язык из «Предпочитаемых языков» Windows (часто ru при английском интерфейсе), иначе язык
    интерфейса Windows, иначе локаль процесса."""
    if sys.platform == "win32":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\International\User Profile") as key:
                langs = winreg.QueryValueEx(key, "Languages")[0]
            if langs:
                return norm(langs[0])
        except OSError:
            pass
        try:
            import ctypes

            lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            return "ru" if lang_id & 0x3FF == 0x19 else "en"     # PRIMARYLANGID(LANG_RUSSIAN) = 0x19
        except Exception:  # noqa: BLE001 - тогда по локали
            pass
    try:
        name = locale.getlocale()[0] or ""
    except ValueError:
        name = ""
    return "ru" if name and norm(name) == "ru" else "en"


def resolve(cli: str | None, settings: dict) -> str:
    if cli:
        return norm(cli)
    if settings.get("lang") in LANGS:
        return settings["lang"]
    return system_lang()
