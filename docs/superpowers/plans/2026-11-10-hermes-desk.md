# Hermes Desk Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Настольный «мини-монитор» на M5Stack CoreS3 SE, который показывает работу Hermes Agent из открытой сессии Hermes Desktop и служит ему USB-микрофоном и динамиком.

**Architecture:** Три части с одним общим контрактом. Прошивка (ESP-IDF) делает девайс USB-аудиоустройством + последовательным портом и рисует экран из JSON-снимков. Мост (Python, Windows) подключается к шлюзу Hermes вторым зрителем, сворачивает события в снимок и шлёт его в порт. Корпус — параметрическая модель CadQuery, на выходе STL/STEP.

**Tech Stack:** Python 3.11+ (pytest, websockets, pyserial, vosk, sounddevice, tkinter), CadQuery 2.x, ESP-IDF v5.4 в Docker-образе `espressif/idf:release-v5.4` (TinyUSB, LVGL 9, cJSON), M5Stack CoreS3 SE.

**Spec:** `docs/2026-11-10-hermes-desk-design.md`

## Global Constraints

- Исходники и установка Hermes не изменяются. Разрешено только `hermes config set` с предварительной копией `config.yaml`.
- Звук с микрофона не покидает ПК; мост не открывает сетевых соединений, кроме `127.0.0.1`.
- Мост не создаёт своих сессий Hermes: только `session.resume` к существующей.
- Протокол девайс ↔ мост: одна строка JSON на сообщение, UTF-8, `\n`, версия `"v":1`, строка ≤ 2048 байт.
- Состояния: ровно `idle | listening | working | speaking | stopped | error`.
- Экран 320×240, альбомная ориентация; раскладка по `.superpowers/brainstorm/258-1794267508/content/screen-states.html`.
- Полоса контекста желтеет при `pct >= 80`.
- Экран «НЕТ СВЯЗИ С ПК» в прошивке — после 5 с без сообщений; мост шлёт снимок при каждом изменении и не реже раза в 2 с.
- Долгое нажатие — от 0,8 с. ОСТАНОВЛЕН держится 5 с.
- Корпус: наклон лица 18°, печать без поддержек, слой 0,2, сопло 0,4, зазор под модуль 0,3 мм на сторону, стенка ≥ 2,0 мм.
- Тексты интерфейса — по-русски, в точности как в макете.
- Формы сообщений Hermes берутся из `%LOCALAPPDATA%\hermes\hermes-agent\tui_gateway\contracts\*.py`, не угадываются.

## Review Focus

1. Кабель USB выдернут и вставлен во время хода — мост не падает, находит порт заново, экран восстанавливается с первым снимком.
2. Hermes Desktop закрыт или шлюз перезапущен — мост шлёт `state:"error"`, переподключается с нарастающей паузой (1→2→4…→30 с) и сам возвращается к активной сессии.
3. Длинные, многострочные тексты и символы вне шрифта (эмодзи, CJK) в задании и ленте — одна строка нужной ширины, переводы строк → пробел, неизвестные символы → `?`, обрезка с `…`.
4. Битая, оборванная или слишком длинная строка JSON в прошивку — строка отбрасывается, экран не меняется, буфер не переполняется.
5. Расход контекста неизвестен (`context_max` 0 или отсутствует) — `"ctx":null`, на экране «контекст —», без деления на ноль.

## File Structure

```
protocol/PROTOCOL.md            контракт девайс ↔ мост
protocol/samples/*.json         эталонные снимки (по одному на экран), общие для тестов моста и прошивки
bridge/pyproject.toml
bridge/hermes_desk/snapshot.py  модель снимка, обрезка текста, сериализация
bridge/hermes_desk/reducer.py   события шлюза → состояние
bridge/hermes_desk/gateway.py   клиент шлюза Hermes (интерфейс + реализация)
bridge/hermes_desk/link.py      последовательный порт: поиск, отправка, чтение, переподключение
bridge/hermes_desk/stopword.py  «Гермес, стоп» (Vosk)
bridge/hermes_desk/simulator.py окно-эмулятор экрана и проигрывание трасс
bridge/hermes_desk/app.py       сборка всего вместе, CLI
bridge/hermes_desk/install.py   настройка Hermes, автозапуск
bridge/tools/probe.py           проба живого шлюза, запись трасс
bridge/tests/…                  pytest; fixtures/*.jsonl — записанные трассы
enclosure/params.py             все размеры
enclosure/parts.py              body(), cover(), gauge()
enclosure/build.py              экспорт STL/STEP + картинка сборки
enclosure/tests/test_geometry.py
firmware/main/proto.[ch]        разбор снимка в структуру (без зависимостей от железа)
firmware/main/ui.[ch]           экраны LVGL из структуры
firmware/main/usb_dev.[ch]      USB-композит UAC + CDC
firmware/main/audio.[ch]        микрофоны → USB, USB → динамик
firmware/main/app_main.c        запуск, тач, таймаут связи
firmware/host/                  сборка proto+ui под Linux: тесты и PNG экранов
README.md                       покупки, печать, сборка, прошивка, установка
```

---

## Часть A — контракт

### Task 1: Каркас проекта и протокол

**Files:**
- Create: `.gitignore`, `protocol/PROTOCOL.md`, `protocol/samples/{idle,listening,working,speaking,ctx_warn,stopped,error}.json`

**Interfaces:**
- Produces: формат снимка и событий (ниже) — им пользуются Task 3, 5, 13, 14, 16.

Снимок (мост → девайс):

| Поле | Тип | Правило |
|---|---|---|
| `v` | int | `1` |
| `state` | str | одно из шести состояний |
| `ctx` | объект или `null` | `{"used":int,"max":int,"pct":int 0..100}` |
| `task` | str | ≤ 31 символ |
| `feed` | массив ≤ 5 | `{"s":"ok"\|"err"\|"run","tool":str ≤ 10,"text":str ≤ 28}` |
| `step` | int | номер текущего шага, 0 вне хода |
| `elapsed` | int | секунды с начала хода |
| `text` | str | ≤ 240 символов: распознанная речь или ответ |
| `last` | str | ≤ 30 символов: итог последнего хода |

События (девайс → мост): `{"v":1,"ev":"hello","fw":"<semver>"}`, `{"v":1,"ev":"tap"}`, `{"v":1,"ev":"hold"}`, `{"v":1,"ev":"audio","mic":bool,"spk":bool}` (при смене активности потоков, не чаще 5 раз/с).

- [ ] **Step 1:** `git init`; `.gitignore` с `.superpowers/`, `__pycache__/`, `.venv/`, `build/`, `enclosure/out/`, `managed_components/`, `sdkconfig`.
- [ ] **Step 2:** Написать `protocol/PROTOCOL.md` с таблицей выше, порогами из Global Constraints и правилом «неизвестные поля игнорируются».
- [ ] **Step 3:** Написать семь файлов-образцов, перенеся тексты из макета `screen-states.html` (экран 3 → `working.json`, экран 5 → `ctx_warn.json` с `pct:88` и т. д.).
- [ ] **Step 4:** Проверка: `python -c "import json,glob;[json.load(open(f,encoding='utf-8')) for f in glob.glob('protocol/samples/*.json')]"` — без ошибок. Если `python` на PATH нет, использовать `py -3` или поставить Python через `winget install Python.Python.3.12` и записать выбранную команду в README.
- [ ] **Step 5:** Commit `chore: scaffold and device protocol`.

---

## Часть B — мост

### Task 2: Проба живого шлюза Hermes (риск 2 из спеки)

**Files:**
- Create: `bridge/pyproject.toml`, `bridge/tools/probe.py`, `docs/spike-gateway.md`, `bridge/tests/fixtures/turn_tools.jsonl`, `bridge/tests/fixtures/turn_voice.jsonl`

**Interfaces:**
- Produces: `docs/spike-gateway.md` с разделами **Transport** (URL, способ авторизации, откуда берётся тикет/токен), **Attach** (точные вызовы и ответы для `session.active_list`, `session.resume`), **Events** (какие события реально пришли второму зрителю), **Voice** (приходят ли `wake.detected`/`voice.*`; признак начала и конца озвучки), **Control** (работают ли `voice.record` и `session.interrupt` от второго клиента). Трассы — строки `{"t":float,"event":str,"payload":{...}}`.

- [ ] **Step 1:** Прочитать, как локальные клиенты Hermes получают доступ к `/api/ws`: `hermes_cli/` (запуск TUI/Desktop), `tui_gateway/server.py`, `website/docs/user-guide/features/web-dashboard.md` (раздел про `/api/ws`), `website/docs/developer-guide/gateway-local-sessions.md`. Записать найденный путь в **Transport**.
- [ ] **Step 2:** `probe.py`: подключиться, вызвать `session.active_list`, `session.resume` к самой свежей сессии, писать все входящие кадры в JSONL (`--out`). Только чтение; `--interrupt` и `--record` — отдельные флаги для Step 4.
- [ ] **Step 3:** Попросить владельца дать агенту в Desktop задание с 2–3 инструментами (например «покажи git status в любой папке и прочитай один файл»); сохранить трассу `turn_tools.jsonl`. Убедиться, что в ней есть `message.start`, `tool.start`, `tool.complete`, `session.usage`, `message.complete`.
- [ ] **Step 4:** С согласия владельца проверить `--record` (запись голоса стартует в Desktop) и `--interrupt` (ход и озвучка останавливаются); сохранить `turn_voice.jsonl`.
- [ ] **Step 5:** Заполнить `docs/spike-gateway.md`. Если штатного доступа нет — записать выбранный запасной путь из спеки (плагин Desktop или `session.events.since`) и поправить Task 6 под него до его начала. Если голосовые события не приходят — источник СЛУШАЮ/ГОВОРЮ = событие `audio` от прошивки.
- [ ] **Step 6:** Удалить из трасс секреты и личные пути (заменить на `<redacted>`). Commit `docs: gateway spike and recorded traces`.

### Task 3: Модель снимка

**Files:**
- Create: `bridge/hermes_desk/snapshot.py`, `bridge/tests/test_snapshot.py`

**Interfaces:**
- Produces:
  - `clean(text: str, limit: int) -> str` — переводы строк и табы → пробел, схлопнуть пробелы, символы вне набора (ASCII 0x20–0x7E, кириллица U+0400–U+045F, `«»…—№`) → `?`, длиннее `limit` → обрезать до `limit-1` и добавить `…`.
  - `@dataclass FeedItem(s: str, tool: str, text: str)`
  - `@dataclass Ctx(used: int, max: int, pct: int)`
  - `@dataclass Snapshot(state, ctx: Ctx | None, task, feed: list[FeedItem], step, elapsed, text, last)` с `to_line() -> bytes` (JSON + `\n`, `ensure_ascii=False`, без пробелов) — применяет лимиты из Task 1 и оставляет последние 5 записей ленты.

- [ ] **Step 1: Тесты**

```python
def test_clean_multiline_and_emoji():
    assert clean("git\nlog  -5 🚀", 28) == "git log -5 ?"
def test_clean_truncates_with_ellipsis():
    assert clean("x" * 40, 28) == "x" * 27 + "…"
def test_to_line_limits_and_size():
    s = Snapshot("working", Ctx(114000, 200000, 57), "з" * 100,
                 [FeedItem("ok", "terminal_tool_long", "a" * 99)] * 9, 4, 72, "т" * 999, "л" * 99)
    line = s.to_line(); d = json.loads(line)
    assert line.endswith(b"\n") and len(line) <= 2048
    assert len(d["task"]) == 31 and len(d["feed"]) == 5
    assert len(d["feed"][0]["tool"]) == 10 and len(d["feed"][0]["text"]) == 28
    assert len(d["text"]) == 240 and len(d["last"]) == 30 and d["v"] == 1
def test_ctx_none_serializes_null():
    assert json.loads(Snapshot("idle", None, "", [], 0, 0, "", "").to_line())["ctx"] is None
def test_samples_roundtrip():  # каждый protocol/samples/*.json проходит через Snapshot без изменений
```

- [ ] **Step 2:** `pytest bridge/tests/test_snapshot.py -v` → FAIL (нет модуля).
- [ ] **Step 3:** Реализовать `snapshot.py`.
- [ ] **Step 4:** `pytest bridge/tests/test_snapshot.py -v` → PASS.
- [ ] **Step 5:** Commit `feat(bridge): snapshot model`.

### Task 4: Свёртка событий в состояние

**Files:**
- Create: `bridge/hermes_desk/reducer.py`, `bridge/tests/test_reducer.py`

**Interfaces:**
- Consumes: `Snapshot`, `FeedItem`, `Ctx`, `clean` (Task 3); трассы Task 2.
- Produces: `class Reducer` с методами `apply(event: str, payload: dict, now: float) -> None`, `set_task(text: str) -> None`, `set_gateway_ok(ok: bool) -> None`, `set_audio(mic: bool, spk: bool, now: float) -> None`, `snapshot(now: float) -> Snapshot`.

Правила:
- `message.start` → `working`, лента пуста, `step=0`, старт отсчёта `elapsed`.
- `tool.start` → запись `run` (`tool=name`, `text=preview or args_text or ""`), `step += 1`.
- `tool.complete` → запись с тем же `tool_id` становится `err`, если `result` — словарь с непустым `error` или ненулевым `exit_code`; иначе `ok`.
- `session.usage` и `message.complete.usage` → `ctx` из `usage.context_used/context_max/context_percent`; при `context_max` ≤ 0 или отсутствии → `None`.
- `message.complete`: `status` прерван/отменён → `stopped` на 5 с, затем `idle`; иначе `idle`, `last` = первые слова ответа; `text` = ответ.
- `wake.detected`, `voice.status` со state записи/распознавания → `listening`; `voice.partial` → `text`; `voice.transcript` с текстом → `set_task(text)`.
- Озвучка: источник начала/конца — тот, что записан в `docs/spike-gateway.md` § Voice; при `set_audio(spk=True)` вне хода → `speaking`, при `spk=False` дольше 1 с → `idle`.
- `set_gateway_ok(False)` → `error` поверх всего, `last="нет связи с Hermes"`.
- Неизвестные события игнорируются.

- [ ] **Step 1: Тесты**

```python
def test_tool_turn_from_trace():       # проиграть turn_tools.jsonl: в середине state=="working", step>=1,
                                       # последняя запись ленты s=="run"; в конце state=="idle", все записи ok/err
def test_tool_error_marks_err():       # tool.complete с result={"exit_code":1} → s=="err"
def test_usage_sets_ctx():             # usage {context_used:114000, context_max:200000, context_percent:57} → Ctx(114000,200000,57)
def test_usage_without_max_is_none():  # context_max 0 и отсутствие usage → snapshot.ctx is None
def test_interrupted_holds_stopped_5s(): # message.complete status прерван на t=10: t=14.9 → "stopped", t=15.1 → "idle"
def test_listening_and_partial():      # wake.detected → "listening"; voice.partial {"text":"найди"} → text=="найди"
def test_gateway_down_is_error():      # set_gateway_ok(False) → "error"; True → прежнее состояние
def test_unknown_event_ignored():      # apply("pet.changed", {...}) не меняет снимок
def test_elapsed_counts_from_start():  # message.start t=100, snapshot(t=172).elapsed == 72
```

- [ ] **Step 2:** `pytest bridge/tests/test_reducer.py -v` → FAIL.
- [ ] **Step 3:** Реализовать `Reducer`. Значения `status`, означающие прерывание, взять из `TurnStatus` в `tui_gateway/contracts/events.py`.
- [ ] **Step 4:** `pytest bridge/tests/test_reducer.py -v` → PASS.
- [ ] **Step 5:** Commit `feat(bridge): event reducer`.

### Task 5: Связь с девайсом

**Files:**
- Create: `bridge/hermes_desk/link.py`, `bridge/tests/test_link.py`

**Interfaces:**
- Produces: `find_port() -> str | None` (порт, у которого USB product == `"Hermes Desk"`); `class DeviceLink(port_factory=serial.Serial)` с `async run(get_snapshot: Callable[[], Snapshot], on_event: Callable[[dict], None])` — шлёт снимок при изменении и каждые 2 с, читает строки-события, при ошибке порта ждёт 1 с и ищет порт заново.

- [ ] **Step 1: Тесты** (с поддельным портом)

```python
def test_sends_on_change_and_heartbeat()   # без изменений за 4.1 с отправлено 3 строки; при изменении — сразу
def test_parses_device_events()            # b'{"v":1,"ev":"tap"}\n' → on_event({"v":1,"ev":"tap"})
def test_garbage_line_ignored()            # b'\xff\xfe{oops\n' не вызывает on_event и не роняет цикл
def test_reconnects_after_port_error()     # write бросает SerialException → новый порт открыт, отправка продолжается
def test_no_device_keeps_waiting()         # find_port() == None → цикл жив, без исключений
```

- [ ] **Step 2:** FAIL → **Step 3:** реализовать → **Step 4:** PASS (`pytest bridge/tests/test_link.py -v`).
- [ ] **Step 5:** Commit `feat(bridge): serial device link`.

### Task 6: Клиент шлюза

**Files:**
- Create: `bridge/hermes_desk/gateway.py`, `bridge/tests/test_gateway.py`

**Interfaces:**
- Consumes: `docs/spike-gateway.md` (Transport, Attach, Control).
- Produces: `class Gateway` с `async run(on_event: Callable[[str, dict], None], on_status: Callable[[bool], None])`, `async interrupt() -> None`, `async record() -> None`, свойством `session_id: str | None`. Сам следит за активной сессией: опрашивает `session.active_list` раз в 3 с и переключается на сессию с самой свежей активностью.

- [ ] **Step 1: Тесты** против поддельного WebSocket-сервера, говорящего кадрами из спайка

```python
def test_attaches_to_most_recent_session()
def test_forwards_events_of_attached_session_only()
def test_switches_when_active_session_changes()
def test_backoff_on_disconnect()        # паузы 1,2,4,8,16,30,30; on_status(False) затем on_status(True)
def test_interrupt_and_record_send_expected_calls()  # session.interrupt / voice.record с session_id
def test_never_creates_session()        # в отправленных кадрах нет session.create и prompt.submit
```

- [ ] **Step 2:** FAIL → **Step 3:** реализовать → **Step 4:** PASS (`pytest bridge/tests/test_gateway.py -v`).
- [ ] **Step 5:** Живая проверка: `python -m hermes_desk.app --print` печатает снимки во время хода в Desktop; сверить глазами с окном Desktop (инструменты, проценты контекста).
- [ ] **Step 6:** Commit `feat(bridge): hermes gateway client`.

### Task 7: Симулятор экрана

**Files:**
- Create: `bridge/hermes_desk/simulator.py`, `bridge/tests/test_simulator.py`

**Interfaces:**
- Consumes: `Snapshot`, `Reducer`.
- Produces: `layout(snapshot: Snapshot) -> list[DrawOp]` (чистая функция: что и где рисуется на 320×240) и `run_window(get_snapshot)` (tkinter, масштаб ×2, клик = `tap`, удержание ≥ 0,8 с = `hold`); `replay(path, speed)` — проигрывает трассу через `Reducer`. Раскладка `layout` — справочная для Task 14.

- [ ] **Step 1: Тесты** на `layout`

```python
def test_bar_width_matches_pct()        # pct=57 → ширина заполнения 0.57 * ширины полосы
def test_bar_turns_amber_at_80()        # pct=79 зелёная, pct=80 жёлтая
def test_ctx_none_shows_dash()          # текст "контекст —"
def test_each_sample_has_expected_title()  # idle→"ГОТОВ", listening→"СЛУШАЮ", working→"РАБОТАЮ",
                                           # speaking→"ГОВОРЮ", stopped→"ОСТАНОВЛЕН", error→"НЕТ СВЯЗИ"
```

- [ ] **Step 2:** FAIL → **Step 3:** реализовать → **Step 4:** PASS.
- [ ] **Step 5:** `python -m hermes_desk.app --simulate --replay bridge/tests/fixtures/turn_tools.jsonl` — окно показывает ход; снять скриншот и сравнить с макетом.
- [ ] **Step 6:** Commit `feat(bridge): screen simulator`.

### Task 8: «Гермес, стоп» и касания

**Files:**
- Create: `bridge/hermes_desk/stopword.py`, `bridge/tests/test_stopword.py`, `bridge/tests/fixtures/stop_ru.wav`, `bridge/tests/fixtures/speech_ru.wav`

**Interfaces:**
- Produces: `class StopListener(model_dir, device_name="Hermes Desk")` с `feed(pcm16: bytes) -> bool` (True один раз на срабатывание; грамматика Vosk `["гермес стоп", "[unk]"]`, 16 кГц моно) и `async run(on_stop)`; повторное срабатывание не раньше чем через 2 с. Модель `vosk-model-small-ru-0.22` скачивается установщиком (Task 9) в `%LOCALAPPDATA%\HermesDesk\models`.

- [ ] **Step 1:** Записать с владельцем два WAV 16 кГц моно: «Гермес, стоп» ×3 и 20 с обычной речи без этой фразы (в т. ч. слова «стоп» и «Гермес» по отдельности).
- [ ] **Step 2: Тесты**

```python
def test_detects_phrase()            # stop_ru.wav → ровно 3 срабатывания
def test_no_false_trigger()          # speech_ru.wav → 0 срабатываний
def test_cooldown()                  # один и тот же фрагмент дважды подряд в пределах 2 с → 1 срабатывание
```

- [ ] **Step 3:** FAIL → **Step 4:** реализовать → **Step 5:** PASS (`pytest bridge/tests/test_stopword.py -v`).
- [ ] **Step 6:** Commit `feat(bridge): russian stop phrase`.

### Task 9: Сборка моста и установщик

**Files:**
- Create: `bridge/hermes_desk/app.py`, `bridge/hermes_desk/install.py`, `bridge/tests/test_app.py`, `bridge/tests/test_install.py`

**Interfaces:**
- Consumes: всё из Task 3–8.
- Produces: CLI `python -m hermes_desk.app [--simulate] [--replay PATH] [--print]`; `python -m hermes_desk.install [--uninstall]`. Связи: `tap` → `Gateway.record()`; `hold` и стоп-фраза → `Gateway.interrupt()`; `audio` → `Reducer.set_audio`; статус шлюза → `Reducer.set_gateway_ok`. Лог: `%LOCALAPPDATA%\HermesDesk\bridge.log`, ротация 1 МБ × 3.

Установщик: копия `~/.hermes/config.yaml` → `config.yaml.hermes-desk.bak` (не перезаписывать существующую копию); `hermes config set` для `wake_word.enabled true`, `wake_word.surface gui`, `wake_word.input_device "Hermes Desk"`, `wake_word.start_new_session false`, русский голос TTS (ключи сверить с `website/docs/user-guide/features/tts.md`); скачать модель Vosk; ярлык в `shell:startup`; открыть `ms-settings:apps-volume` с подсказкой про назначение устройства приложению Hermes. `--uninstall` возвращает копию конфига и удаляет ярлык.

- [ ] **Step 1: Тесты**

```python
def test_tap_calls_record_and_hold_calls_interrupt()
def test_stop_phrase_calls_interrupt()
def test_device_unplug_then_replug_keeps_running()      # Review Focus 1: поддельный порт падает и возвращается
def test_gateway_restart_shows_error_then_recovers()    # Review Focus 2
def test_install_backs_up_config_once(tmp_path)         # второй запуск не затирает .bak
def test_install_sets_expected_keys(tmp_path)           # перехват вызовов hermes config set: четыре ключа wake_word.* с точными значениями
def test_uninstall_restores_config(tmp_path)
```

- [ ] **Step 2:** FAIL → **Step 3:** реализовать → **Step 4:** `pytest bridge -v` → всё PASS.
- [ ] **Step 5:** Commit `feat(bridge): app wiring and installer`.

---

## Часть C — корпус

### Task 10: Размеры и пробная рамка

**Files:**
- Create: `enclosure/params.py`, `enclosure/parts.py` (функция `gauge()`), `enclosure/build.py`, `enclosure/tests/test_geometry.py`

**Interfaces:**
- Produces: `params.py` с константами (мм): `MOD_W=54.0, MOD_H=54.0, MOD_T=15.5, FIT=0.3, WALL=2.0, TILT_DEG=18, BODY_W=72, BODY_H=76, BODY_D=70, FOOT_D=8, FOOT_DEPTH=1.0`, а также `WINDOW_W, WINDOW_H, WINDOW_OFFSET, MIC_HOLES, SPEAKER_SLOTS, USB_SIDE, USB_OFFSET, POWER_BTN` — из официального чертежа; `gauge() -> cq.Workplane`; `build.py` пишет `enclosure/out/<part>.stl|.step`.

- [ ] **Step 1:** Найти официальный чертёж M5Stack CoreS3 SE (docs.m5stack.com, раздел размеров / STEP-модель) и заполнить параметры расположения экрана, микрофонов, динамика, USB-C, кнопок. Источник и дату записать комментарием в `params.py`. Чего нет в чертеже — пометить `# MEASURE` и вынести в чек-лист README «сверить калибром».
- [ ] **Step 2: Тесты**

```python
def test_gauge_pocket_fits_module()   # внутренний проём рамки == (MOD_W + 2*FIT) × (MOD_H + 2*FIT)
def test_gauge_is_small()             # высота ≤ 4 мм, объём ≤ 4 см³
def test_gauge_exports(tmp_path)      # STL и STEP созданы, STL — замкнутое тело (is_valid)
```

- [ ] **Step 3:** FAIL → **Step 4:** реализовать (`pip install cadquery`) → **Step 5:** PASS (`pytest enclosure -v`).
- [ ] **Step 6:** Commit `feat(enclosure): parameters and fit gauge`.

### Task 11: Корпус

**Files:**
- Modify: `enclosure/parts.py` (функция `body()`), `enclosure/tests/test_geometry.py`

**Interfaces:**
- Consumes: `params.py`.
- Produces: `body() -> cq.Workplane` — коробка `BODY_W×BODY_H×BODY_D` с лицом, наклонённым на `TILT_DEG`; окно экрана `WINDOW_W×WINDOW_H`; изнутри — гнездо под модуль с упорами, модуль вставляется сзади; отверстия микрофонов и прорези динамика по параметрам; три декоративные прорези и рельефная надпись `HERMES` (глубина 0,6 мм) под окном; четыре углубления под ножки; открытая задняя сторона с посадочным бортиком под крышку и двумя бобышками под саморез 2,2 мм.

- [ ] **Step 1: Тесты**

```python
def test_outer_bbox()                 # ≤ 72 × 76 × 70 (+0.5)
def test_face_tilt_is_18deg()         # нормаль передней грани под 18° ± 0.5° к горизонтали
def test_min_wall_thickness()         # нигде не тоньше 2.0 мм (кроме прорезей и надписи) — проверка сечениями
def test_no_overhang_over_45deg_face_down()  # в положении «лицом вниз» нет свесов круче 45° без опоры длиннее 8 мм
def test_module_envelope_fits()       # тело модуля с зазором FIT вставляется сзади без пересечений
def test_window_does_not_cover_mics() # отверстия микрофонов не перекрыты материалом
def test_single_solid_and_valid()
```

- [ ] **Step 2:** FAIL → **Step 3:** реализовать → **Step 4:** PASS.
- [ ] **Step 5:** Commit `feat(enclosure): body`.

### Task 12: Крышка, экспорт и картинка сборки

**Files:**
- Modify: `enclosure/parts.py` (функция `cover()`), `enclosure/build.py`, `enclosure/tests/test_geometry.py`

**Interfaces:**
- Produces: `cover() -> cq.Workplane` — задняя крышка с двумя защёлками, двумя отверстиями под саморез напротив бобышек, прижимными рёбрами, упирающимися в модуль, вентиляционными прорезями в ретро-стиле и вырезом под кабель USB-C снизу с зажимом-лабиринтом. `python enclosure/build.py` → `out/body.stl|step`, `out/cover.stl|step`, `out/gauge.stl|step`, `out/assembly.png` (вид 3/4 спереди и сзади, с модулем-заглушкой).

- [ ] **Step 1: Тесты**

```python
def test_cover_fits_body_with_clearance()  # пересечение body ∩ cover пусто; зазор по бортику 0.2–0.4 мм
def test_cover_ribs_touch_module()         # расстояние от рёбер до задней стенки модуля 0–0.3 мм
def test_cable_slot_width()                # ширина выреза 4.0–5.0 мм (кабель Ø ≤ 4)
def test_screw_holes_align_with_bosses()
def test_build_writes_all_outputs(tmp_path)
```

- [ ] **Step 2:** FAIL → **Step 3:** реализовать → **Step 4:** PASS.
- [ ] **Step 5:** Открыть `out/assembly.png`, сравнить с эскизом варианта B (`enclosure-shape.html`); поправить пропорции, если силуэт не читается как «старый терминал».
- [ ] **Step 6:** Commit `feat(enclosure): cover, exports, assembly render`.

---

## Часть D — прошивка

Сборка — в Docker: `docker run --rm -v "${PWD}/firmware:/project" -w /project espressif/idf:release-v5.4 idf.py build`. Проверить на плате нельзя, пока её нет; каждая задача доводится до «собирается + проходят тесты на хосте».

### Task 13: Проект и разбор протокола

**Files:**
- Create: `firmware/CMakeLists.txt`, `firmware/sdkconfig.defaults`, `firmware/main/CMakeLists.txt`, `firmware/main/idf_component.yml`, `firmware/main/proto.h`, `firmware/main/proto.c`, `firmware/main/app_main.c` (заглушка), `firmware/host/CMakeLists.txt`, `firmware/host/test_proto.c`

**Interfaces:**
- Produces:

```c
typedef enum { ST_IDLE, ST_LISTENING, ST_WORKING, ST_SPEAKING, ST_STOPPED, ST_ERROR } hd_state_t;
typedef struct { char s; char tool[32]; char text[96]; } hd_feed_t;      // s: 'o','e','r'
typedef struct {
    hd_state_t state; bool has_ctx; uint32_t ctx_used, ctx_max; uint8_t ctx_pct;
    char task[96]; hd_feed_t feed[5]; uint8_t feed_n; uint16_t step; uint32_t elapsed;
    char text[768]; char last[96];
} hd_snapshot_t;
bool hd_parse(const char *line, size_t len, hd_snapshot_t *out);   // false → out не изменён
typedef struct { char buf[4096]; size_t n; bool overflow; } hd_linebuf_t;
// кормить байтами; возвращает указатель на готовую строку и её длину, либо NULL
const char *hd_linebuf_push(hd_linebuf_t *lb, uint8_t byte, size_t *len);
```

- [ ] **Step 1: Тесты** (`firmware/host/test_proto.c`, обычный `assert`)

```c
// каждый protocol/samples/*.json разбирается: state, has_ctx, ctx_pct, feed_n, step совпадают с файлом
// working.json: feed[3].s == 'r' && strcmp(feed[3].tool, "terminal") == 0
// "{\"v\":1,\"state\":\"idle\",\"ctx\":null}" → true, has_ctx == false
// "{\"v\":2,...}" → false;  "{oops" → false;  state "dancing" → false;  out после false побайтно прежний
// строка 5000 байт без \n, затем валидная строка: первая отброшена, вторая разобрана (Review Focus 4)
// feed из 9 элементов → feed_n == 5 (последние пять); text 2000 байт → обрезан по границе UTF-8 символа
```

- [ ] **Step 2:** Собрать и запустить на хосте в том же образе: `docker run --rm -v "${PWD}:/w" -w /w/firmware/host espressif/idf:release-v5.4 bash -c "cmake -B build && cmake --build build && ./build/test_proto"` → FAIL.
- [ ] **Step 3:** Реализовать `proto.c` на cJSON.
- [ ] **Step 4:** Та же команда → `ALL PASSED`; затем `idf.py set-target esp32s3 build` в образе → сборка без ошибок.
- [ ] **Step 5:** Commit `feat(fw): project and protocol parser`.

### Task 14: Экраны

**Files:**
- Create: `firmware/main/ui.h`, `firmware/main/ui.c`, `firmware/main/fonts/` (сгенерированные шрифты), `firmware/host/render.c`
- Modify: `firmware/host/CMakeLists.txt`

**Interfaces:**
- Consumes: `hd_snapshot_t`; раскладка — как в `simulator.layout` (Task 7) и макете.
- Produces: `void ui_init(lv_display_t *disp); void ui_show(const hd_snapshot_t *s); void ui_show_no_link(void);` — без обращений к железу. `firmware/host/render` рисует каждый образец LVGL-ом в буфер и пишет `firmware/host/out/<sample>.png` и `no_link.png`.

Шрифт: JetBrains Mono (OFL) через `lv_font_conv`, размеры 12, 14 и 24 px, диапазоны `0x20-0x7E,0x400-0x45F` и символы `«»…—№`. Значки состояния (● ◉ ▶ ♪ ■ ✓) рисуются объектами LVGL, не глифами. Цвета — из макета: фон `#07120d`, основной `#5dffa0`, приглушённый `#3aa56a`, светлый `#d8ffe8`, предупреждение `#ffc45d`, стоп `#ff6b5d`.

- [ ] **Step 1: Тесты** в `render.c`

```c
// для ctx_warn.json цвет пикселя в середине заполненной части полосы == #ffc45d; для working.json == #5dffa0
// ширина заполненной части полосы при pct=57 равна round(0.57 * ширины полосы) ± 1 px
// idle.json с ctx:null — рендер завершается, полоса пустая (Review Focus 5)
// ни один образец не пишет за пределы буфера 320×240 (канарейки вокруг буфера целы)
```

- [ ] **Step 2:** Сборка и запуск `render` в образе → FAIL.
- [ ] **Step 3:** Сгенерировать шрифты, реализовать `ui.c`.
- [ ] **Step 4:** `render` → `ALL PASSED`, семь PNG + `no_link.png` созданы.
- [ ] **Step 5:** Открыть PNG и сравнить с макетом и со скриншотом симулятора; поправить отступы и размеры шрифта.
- [ ] **Step 6:** `idf.py build` для esp32s3 → без ошибок. Commit `feat(fw): lvgl screens`.

### Task 15: USB-композит и звук

**Files:**
- Create: `firmware/main/usb_dev.h`, `firmware/main/usb_dev.c`, `firmware/main/audio.h`, `firmware/main/audio.c`
- Modify: `firmware/sdkconfig.defaults`, `firmware/main/idf_component.yml`

**Interfaces:**
- Produces: `esp_err_t usb_dev_init(void)` (одно устройство: UAC2 микрофон 16 кГц/16 бит/моно + динамик 16 кГц/16 бит/моно + CDC-ACM; строка продукта ровно `Hermes Desk`); `int usb_cdc_read(uint8_t *buf, size_t n, TickType_t to); int usb_cdc_write(const uint8_t *buf, size_t n);` `esp_err_t audio_init(void)`; `bool audio_mic_active(void); bool audio_spk_active(void);` (поток шёл в последние 300 мс).

- [ ] **Step 1:** Прочитать актуальную документацию: компонент `espressif/usb_device_uac` (esp-iot-solution), пример TinyUSB `uac2_headset`, BSP `espressif/m5stack_core_s3` (кодек ES7210, усилитель AW88298, питание AXP2101). Выбрать: расширить дескрипторы компонента UAC интерфейсом CDC либо собрать композит напрямую на TinyUSB. Записать выбор и причины в `firmware/README.md`.
- [ ] **Step 2:** Реализовать `usb_dev.c` и `audio.c`: микрофон 1 → USB IN; USB OUT → динамик; громкость и mute из запросов UAC применяются к усилителю; при отсутствии потока динамик заглушён.
- [ ] **Step 3:** Проверка эха (риск 4): выяснить по схеме CoreS3 SE, заведён ли опорный сигнал динамика на свободный канал ES7210. Если да — включить AEC из ESP-SR AFE перед отдачей в USB; если нет — записать это в `firmware/README.md` и оставить мост приглушать стоп-слушателя, пока `spk` активен (правка в `bridge/hermes_desk/app.py` + тест `test_stop_listener_muted_while_speaking`).
- [ ] **Step 4:** `idf.py build` → без ошибок; размер приложения < 3 МБ. Проверить скриптом, что в бинарных дескрипторах есть классы Audio (0x01) и CDC (0x02/0x0A) и строка `Hermes Desk`.
- [ ] **Step 5:** Commit `feat(fw): usb audio + serial composite`.

### Task 16: Запуск, тач, таймаут связи

**Files:**
- Modify: `firmware/main/app_main.c`
- Create: `firmware/main/input.h`, `firmware/main/input.c`, `firmware/host/test_input.c`

**Interfaces:**
- Consumes: `hd_linebuf_push`, `hd_parse`, `ui_show`, `ui_show_no_link`, `usb_cdc_*`, `audio_*_active`.
- Produces: `typedef enum { IN_NONE, IN_TAP, IN_HOLD } hd_input_t; hd_input_t input_feed(bool touched, uint32_t now_ms);` — чистая функция: отпускание раньше 800 мс → `IN_TAP`; удержание 800 мс → `IN_HOLD` один раз, без `IN_TAP` при отпускании; дребезг короче 30 мс игнорируется.

Главный цикл: при старте отправить `hello` с версией; байты CDC → `hd_linebuf_push` → `hd_parse` → `ui_show`; 5000 мс без валидной строки → `ui_show_no_link`; `input_feed` → `tap`/`hold` в CDC; смена `audio_*_active` → событие `audio`, не чаще раза в 200 мс. Яркость подсветки 60 %.

- [ ] **Step 1: Тесты** `test_input.c`

```c
// касание 0..200 мс → один IN_TAP на отпускании
// касание 0..1000 мс → один IN_HOLD на 800 мс, на отпускании IN_NONE
// касание 0..20 мс → ничего
// два тапа подряд → два IN_TAP
```

- [ ] **Step 2:** хост-сборка → FAIL → **Step 3:** реализовать → **Step 4:** `ALL PASSED`; `idf.py build` → без ошибок.
- [ ] **Step 5:** Commit `feat(fw): main loop, touch, link timeout`.

---

### Task 17: README и итоговая проверка

**Files:**
- Create: `README.md`
- Modify: `docs/2026-11-10-hermes-desk-design.md` (если по ходу что-то изменилось)

- [ ] **Step 1:** README по-русски: что купить (таблица из спеки), как печатать (сначала `gauge`, затем `body` лицом вниз и `cover`; параметры печати), чек-лист «сверить калибром» из Task 10, сборка в картинках из `assembly.png`, прошивка одной командой (`docker run … idf.py -p COMx flash` либо веб-флешер с готовым `.bin`), установка моста (`python -m hermes_desk.install`), первая проверка по шагам, что делать при каждом из пяти рисков спеки.
- [ ] **Step 2:** Полный прогон: `pytest bridge enclosure -v`; хост-тесты прошивки; `idf.py build`; `python enclosure/build.py`. Всё зелёное, выходные файлы на месте.
- [ ] **Step 3:** Живой прогон моста с симулятором на настоящем Hermes владельца: ход с инструментами, «Гермес, стоп» в микрофон ПК, закрытие и открытие Desktop. Записать в README раздел «Что проверено / что ждёт платы».
- [ ] **Step 4:** Commit `docs: build guide and verification report`.
