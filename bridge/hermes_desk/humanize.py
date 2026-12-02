"""Шаги агента человеческим языком: имя инструмента -> действие, его аргументы -> короткая деталь.

Экран показывает «Правлю файл · ui.c», а не «execute_c… import os, re». Деталь берётся из поля `context`,
которое Hermes сам кладёт в tool.start (имя файла, запрос, начало команды); у путей остаётся имя файла.
"""
from __future__ import annotations

import re

ACTION_MAX = 16

ACTIONS = {
    "ru": {
        "read_file": "Читаю файл", "write_file": "Пишу файл", "patch": "Правлю файл", "search_files": "Ищу в файлах",
        "terminal": "Команда", "execute_code": "Запускаю код", "process_manage": "Процессы", "process": "Процессы",
        "web_search": "Ищу в сети", "web_extract": "Читаю страницу", "x_search": "Ищу в X",
        "browser_exec": "Браузер", "computer_use": "Управляю ПК",
        "delegate_task": "Подзадачи", "vision_analyze": "Смотрю картинку", "image_generate": "Рисую",
        "text_to_speech": "Озвучиваю", "clarify": "Спрашиваю тебя", "todo": "План", "todo_list": "План",
        "skill_view": "Читаю навык", "skills_list": "Навыки", "skill_manage": "Учу навык",
        "memory": "Запоминаю", "context_notes": "Запоминаю", "chat_history_lookup": "Вспоминаю",
        "tool_search": "Ищу инструмент", "tool_describe": "Ищу инструмент", "cronjob_manage": "Расписание",
        "send_message": "Пишу сообщение",
    },
    "en": {
        "read_file": "Reading file", "write_file": "Writing file", "patch": "Editing file",
        "search_files": "Searching files", "terminal": "Command", "execute_code": "Running code",
        "process_manage": "Processes", "process": "Processes",
        "web_search": "Web search", "web_extract": "Reading page", "x_search": "Searching X",
        "browser_exec": "Browser", "computer_use": "Using the PC",
        "delegate_task": "Subtasks", "vision_analyze": "Viewing image", "image_generate": "Drawing",
        "text_to_speech": "Speaking", "clarify": "Asking you", "todo": "Plan", "todo_list": "Plan",
        "skill_view": "Reading skill", "skills_list": "Skills", "skill_manage": "Learning skill",
        "memory": "Remembering", "context_notes": "Remembering", "chat_history_lookup": "Recalling",
        "tool_search": "Finding a tool", "tool_describe": "Finding a tool", "cronjob_manage": "Schedule",
        "send_message": "Sending message",
    },
}
PREFIXES = {
    "ru": (("kanban_", "Канбан"), ("spotify_", "Spotify"), ("browser_", "Браузер"), ("ha_", "Цели"),
           ("whiteboard_", "Доска"), ("security_", "Безопасность"), ("work_", "Работа")),
    "en": (("kanban_", "Kanban"), ("spotify_", "Spotify"), ("browser_", "Browser"), ("ha_", "Goals"),
           ("whiteboard_", "Whiteboard"), ("security_", "Security"), ("work_", "Work")),
}
FALLBACK = {"ru": "Инструмент", "en": "Tool"}
_PATH = re.compile(r"^[\w.~-]*[/\\]")


def base_name(name) -> str:
    """mcp__server__tool и mcp__tool -> tool."""
    name = str(name or "").strip()
    if name.startswith("mcp__"):
        name = name.split("__")[-1]
    return name


def action(name, args=None, lang: str = "ru") -> str:
    lang = lang if lang in ACTIONS else "en"
    name = base_name(name)
    if name == "tool_call" and isinstance(args, dict):           # вызов отложенного инструмента: смотрим, какого
        calls = args.get("calls")
        if isinstance(calls, list) and calls and isinstance(calls[0], dict):
            return action(calls[0].get("name"), lang=lang)
    if name in ACTIONS[lang]:
        return ACTIONS[lang][name]
    for prefix, label in PREFIXES[lang]:
        if name.startswith(prefix):
            return label
    return (name.replace("_", " ").strip() or FALLBACK[lang])[:ACTION_MAX]


def detail(payload: dict) -> str:
    """Короткая подпись к шагу: имя файла, запрос, команда."""
    text = payload.get("context")
    if not isinstance(text, str) or not text.strip():
        text = _from_args(payload.get("args"))
    text = " ".join(str(text or "").split())
    if _PATH.match(text) or (len(text) > 2 and text[1] == ":" and text[2] in "/\\"):
        text = re.split(r"[/\\]", text.rstrip("/\\"))[-1]       # C:\...\ui.c -> ui.c
    return text


def _from_args(args) -> str:
    if not isinstance(args, dict):
        return ""
    for key in ("path", "file_path", "query", "url", "command", "pattern", "name", "goal", "question"):
        value = args.get(key)
        if isinstance(value, str) and value.strip():
            return value
    for value in args.values():
        if isinstance(value, (str, int, float)) and str(value).strip():
            return str(value)
    return ""
