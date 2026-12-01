# Hermes Desk: памятка для агента

Настольное устройство размером с бейсбольный мяч для Hermes Agent Desktop (Windows 11). Плата **M5Stack CoreS3 SE** работает как USB-гарнитура (микрофон и динамик 16 кГц моно) и COM-порт с экраном состояния. Голос (wake word, STT, TTS) обрабатывает сам Hermes Desktop; плата только даёт звук и показывает состояние.

## Состав
- `bridge/` - Python-мост на ПК (`hermes_desk`): подключается к сессии Hermes через gateway JSON-RPC/WebSocket как второй зритель, превращает события в снимки состояния и шлёт плате JSON-строки (протокол v1, `protocol/`). От платы принимает `hello`, `tap`, `hold`.
- `firmware/` - прошивка ESP-IDF 5.4: экран LVGL (кириллица), тач, USB-композит (UAC2 + CDC). `firmware/components/esp_tinyusb` - локальная копия с включённым Audio Class. Тесты логики без железа: `firmware/host/`.
- `enclosure/` - корпус; `docs/superpowers/plans/` - планы этапов (USB-звук: `2026-12-01-usb-audio.md`).

## Команды
- Тесты моста: `.venv\Scripts\python.exe -m pytest` в `bridge/` (121 passed, 2 skipped). Не использовать `uv run` в `bridge/`: он создаёт venv на Python 3.13.
- Хост-тесты прошивки: `wsl sh firmware/host/run_tests.sh` (108 проверок).
- Запуск моста: из `bridge/` `..\.venv\Scripts\python.exe -m hermes_desk.app -v --no-stop-phrase`. Автозапуск: `python -m hermes_desk.install` (только с согласия пользователя).
- Сборка прошивки: Docker с ESP-IDF 5.4, **абсолютный** путь проекта в монтировании; полная сборка около 10 минут. Результат `firmware/build/hermes_desk.bin`.
- Прошивка: `esptool --chip esp32s3 write-flash --flash-mode dio --flash-size 16MB --flash-freq 80m 0x0 bootloader.bin 0x8000 partition-table.bin 0x10000 hermes_desk.bin`. Плату в загрузчик переводит только человек: зажать RST на 2-3 секунды (мигает зелёный светодиод). После прошивки выдернуть и воткнуть кабель, ничего не нажимая, иначе плата остаётся в загрузчике. Загрузчик - 303A:1001, рабочая прошивка - 303A:4001, серийный номер HD0001.

## Факты, которые легко забыть
- `session.interrupt` требует `execution_generation` (из `session.resume` и событий сессии), иначе `stale_generation`. Уже сделано в `gateway.py`.
- `voice.record` отвечает 4015, пока в Hermes не включён `/voice on`. Мост этого включить не может; на экране подсказка «голос выкл: /voice on».
- Тач FT6336U дребезжит: отпускание дебаунсится 120 мс, удержание 800 мс (`firmware/main/input.c`).
- Windows: если порт завис, помогает переткнуть кабель. После смены дескрипторов COM-порт может получить новый номер (сейчас COM5); мост ищет порт по VID/PID/серийнику.
- Микрофон платы из Python открывается через WDM-KS, а MME/DirectSound/WASAPI в песочнице агента отказывали (с другими микрофонами тоже). Hermes открывает устройство через PortAudio.

## Состояние на 2026-12-01
Работает на железе: экран задачи/шагов/контекста, связь с мостом, тап и длинное удержание (стоп), USB-динамик (тон чистый), USB-микрофон (речь rms 300-750, без клиппинга). Коммит `fd775ef`.

В Hermes `config.yaml` (резерв `config.yaml.bak-before-hermesdesk`) добавлено `wake_word.input_device: 'Hermes Desk MME'` (без запятой: sounddevice делит селектор по пробелам, и токен `desk,` не находится в имени `Микрофон (Hermes Desk), MME`; исправлено 2026-12-01, резерв `config.yaml.bak-before-wake-selector-fix`). Первый вариант `Hermes Desk` не подошёл: имя неоднозначно (MME, DirectSound, WASAPI, WDM-KS). Проверить в `%LOCALAPPDATA%\hermes\logs\agent.log` по строке `wake word: opening microphone` открылся ли микрофон платы.

## Автозапуск моста (2026-12-01)
Стоит `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\HermesDesk.vbs`: запускает `.venv\Scripts\pythonw.exe -m hermes_desk.app` из `bridge/` без окна. Окружение `.venv` создано в этой папке на Python 3.11 (`pip install pyserial websockets pytest pytest-asyncio`). Если папку перенесут, пересоздать `.venv` и скрипт: `from hermes_desk.install import write_startup_script, startup_dir`. Убрать автозапуск: удалить `HermesDesk.vbs`.
**Не запускать `python -m hermes_desk.install` целиком:** он ищет конфиг в `~/.hermes` (у пользователя `%LOCALAPPDATA%\hermes\config.yaml`), меняет голос озвучки и `start_new_session`, скачивает модель Vosk (~45 МБ). Модели стоп-фразы нет, мост пишет предупреждение и работает без неё.

## Что осталось
1. Добиться срабатывания wake word с микрофона платы; русское «Эй, Гермес» может не работать на английской встроенной модели.
2. Сделать «Динамики (Hermes Desk)» устройством вывода (озвучка Hermes идёт на устройство по умолчанию).
3. Замерить эхо динамик-микрофон и решить, нужен ли AEC; проверить стоп-фразу «Гермес, стоп» (Vosk) на живых записях.
4. Автозапуск моста (`hermes_desk.install`, после согласия пользователя).
5. Сверить размеры корпуса штангенциркулем; записать живой трейс для теста.
6. Мелочи: блокирующая запись и `comports` на event loop, диапазон кириллицы шире глифов шрифта, `_pending_task` не истекает, обрезка подписи контекста для моделей с 1M токенов.
