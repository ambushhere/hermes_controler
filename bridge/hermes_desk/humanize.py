"""Шаги агента человеческим языком: имя инструмента -> действие, его аргументы -> короткая деталь.

Экран показывает «Правлю файл · ui.c», а не «execute_c… import os, re». Деталь берётся из поля `context`,
которое Hermes сам кладёт в tool.start (имя файла, запрос, начало команды); у путей остаётся имя файла.
"""
from __future__ import annotations

import re

ACTION_MAX = 16

ACTIONS = {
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
}
PREFIXES = (("kanban_", "Канбан"), ("spotify_", "Spotify"), ("browser_", "Браузер"), ("ha_", "Цели"),
            ("whiteboard_", "Доска"), ("security_", "Безопасность"), ("work_", "Работа"))
_PATH = re.compile(r"^[\w.~-]*[/\\]")


def base_name(name) -> str:
    """mcp__server__tool и mcp__tool -> tool."""
    name = str(name or "").strip()
    if name.startswith("mcp__"):
        name = name.split("__")[-1]
    return name


def action(name, args=None) -> str:
    name = base_name(name)
    if name == "tool_call" and isinstance(args, dict):           # вызов отложенного инструмента: смотрим, какого
        calls = args.get("calls")
        if isinstance(calls, list) and calls and isinstance(calls[0], dict):
            return action(calls[0].get("name"))
    if name in ACTIONS:
        return ACTIONS[name]
    for prefix, label in PREFIXES:
        if name.startswith(prefix):
            return label
    return (name.replace("_", " ").strip() or "Инструмент")[:ACTION_MAX]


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
