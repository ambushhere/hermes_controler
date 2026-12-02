# Hermes Desk: памятка для агента

Настольное устройство размером с бейсбольный мяч для Hermes Agent Desktop (Windows 11). Плата **M5Stack CoreS3 SE** работает как USB-гарнитура (микрофон и динамик 16 кГц моно) и COM-порт с экраном состояния. Голос (wake word, STT, TTS) обрабатывает сам Hermes Desktop; плата только даёт звук и показывает состояние.

## Состав
- `bridge/` - Python-мост на ПК (`hermes_desk`): подключается к сессии Hermes через gateway JSON-RPC/WebSocket как второй зритель, превращает события в снимки состояния и шлёт плате JSON-строки (протокол v1, `protocol/`). От платы принимает `hello`, `tap`, `hold`.
- `firmware/` - прошивка ESP-IDF 5.4: экран LVGL (кириллица), тач, USB-композит (UAC2 + CDC). `firmware/components/esp_tinyusb` - локальная копия с включённым Audio Class. Тесты логики без железа: `firmware/host/`.
- `enclosure/` - корпус; `docs/superpowers/plans/` - планы этапов (USB-звук: `2026-12-01-usb-audio.md`).

## Команды
- GitHub: https://github.com/ambushhere/hermes_controler (публичный, ветка `main`). Релизы с прошивкой: тег `vX.Y.Z`, ассеты `hermes_desk-merged.bin` (с 0x0), отдельные .bin, `SHA256SUMS.txt`; merged делается `esptool.py merge_bin` в том же Docker. Push только так: `git -c credential.helper= -c "credential.helper=!gh auth git-credential" push` - встроенный в Hermes git ставит `helper-selector` с окном и виснет.
- Тесты моста: `.venv\Scripts\python.exe -m pytest` в `bridge/` (261 passed, 2 skipped). Не использовать `uv run` в `bridge/`: он создаёт venv на Python 3.13.
- Хост-тесты прошивки: `wsl sh firmware/host/run_tests.sh` (344 проверки).
- Скриншоты экранов без платы: `wsl sh firmware/host/render/render.sh` (настоящие `ui_*.c` + LVGL из `managed_components`, кадры PPM в `/tmp/hd_screens`; первая сборка LVGL ~1,5 мин), затем `uv run --no-project --with pillow python firmware/host/render/to_png.py <ppm> docs/img/screens`. После правок UI перегенерировать картинки README.
- Запуск моста: из `bridge/` `..\.venv\Scripts\python.exe -m hermes_desk.app -v --no-stop-phrase`. Автозапуск: `python -m hermes_desk.install` (только с согласия пользователя).
- Сборка прошивки: Docker с ESP-IDF 5.4, **абсолютный** путь проекта в монтировании; полная сборка около 10 минут. Результат `firmware/build/hermes_desk.bin`.
- Прошивка: `esptool --chip esp32s3 write-flash --flash-mode dio --flash-size 16MB --flash-freq 80m 0x0 bootloader.bin 0x8000 partition-table.bin 0x10000 hermes_desk.bin`. Плату в загрузчик переводит только человек: зажать RST на 2-3 секунды (мигает зелёный светодиод). После прошивки выдернуть и воткнуть кабель, ничего не нажимая, иначе плата остаётся в загрузчике. Загрузчик - 303A:1001, рабочая прошивка - 303A:4001, серийный номер HD0001.

## Факты, которые легко забыть
- `session.interrupt` требует `execution_generation` (из `session.resume` и событий сессии), иначе `stale_generation`. Уже сделано в `gateway.py`.
- `voice.record` отвечает 4015, пока в сессии не включён голос. Мост включает его сам: `slash.exec` с `/voice on` в своей сессии и повтор записи (`Gateway.record`). Проверено 2026-12-01.
- Тач FT6336U дребезжит: отпускание дебаунсится 120 мс, удержание 800 мс (`firmware/main/input.c`).
- Windows: если порт завис, помогает переткнуть кабель. После смены дескрипторов COM-порт может получить новый номер (сейчас COM5); мост ищет порт по VID/PID/серийнику.
- PortAudio в процессе `gateway` перечисляет аудиоустройства один раз при старте. Если плату подключили или перепрошили после запуска, wake word пишет `No input device matching`, а ухо неактивно. Перезапуск окна Hermes не помогает: нужно завершить `python … gateway run` (`Stop-Process`) и запустить Hermes снова. Проверено 2026-12-01: после этого `listening for 'hey hermes'` на `Микрофон (Hermes Desk)`, MME.
- Микрофон платы из Python открывается через WDM-KS, а MME/DirectSound/WASAPI в песочнице агента отказывали (с другими микрофонами тоже). Hermes открывает устройство через PortAudio.

## Состояние на 2026-12-01
Работает на железе: экран задачи/шагов/контекста, связь с мостом, тап и длинное удержание (стоп), USB-динамик (тон чистый), USB-микрофон (речь rms 300-750, без клиппинга). Коммит `fd775ef`.

В Hermes `config.yaml` (резерв `config.yaml.bak-before-hermesdesk`) добавлено `wake_word.input_device: 'Hermes Desk MME'` (без запятой: sounddevice делит селектор по пробелам, и токен `desk,` не находится в имени `Микрофон (Hermes Desk), MME`; исправлено 2026-12-01, резерв `config.yaml.bak-before-wake-selector-fix`). Первый вариант `Hermes Desk` не подошёл: имя неоднозначно (MME, DirectSound, WASAPI, WDM-KS). Проверить в `%LOCALAPPDATA%\hermes\logs\agent.log` по строке `wake word: opening microphone` открылся ли микрофон платы.

## Автозапуск моста (2026-12-01)
Стоит `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\HermesDesk.vbs`: запускает `.venv\Scripts\pythonw.exe -m hermes_desk.app` из `bridge/` без окна. Окружение `.venv` создано в этой папке на Python 3.11 (`pip install pyserial websockets pytest pytest-asyncio`). Если папку перенесут, пересоздать `.venv` и скрипт: `from hermes_desk.install import write_startup_script, startup_dir`. Убрать автозапуск: удалить `HermesDesk.vbs`.
**Не запускать `python -m hermes_desk.install` целиком:** он ищет конфиг в `~/.hermes` (у пользователя `%LOCALAPPDATA%\hermes\config.yaml`), меняет голос озвучки и `start_new_session`, скачивает модель Vosk (~45 МБ). Модели стоп-фразы нет, мост пишет предупреждение и работает без неё.

## Голос: «Эй, Гермес» по-русски (2026-12-01)
- Встроенный wake word Hermes понимает только английское «hey hermes», поэтому русскую фразу слушает мост: `bridge/hermes_desk/stopword.py`, класс `PhraseListener`, Vosk `vosk-model-small-ru-0.22` (`%LOCALAPPDATA%\HermesDesk\models`). Распознавание свободное, без грамматики: с грамматикой модель подгоняла любую речь под «эй гермес» и «гермес стоп» (ложные срабатывания на «Эй, послушай» и на фразе про Германию). Фразы ищутся регуляркой по соседним словам (`match_phrase`).
- Цепочка: «эй гермес» → `voice.record` (Hermes пишет с устройства записи Windows по умолчанию) → `voice.transcript` приходит МОСТУ (тому, кто начал запись), а не окну Desktop → мост отправляет текст через `prompt.submit` с `voice_turn: true`. Окно Desktop ответ видит: `_rebind_live_transport` добавляет подписчика, а не вытесняет. Тап по экрану идёт тем же путём.
- Ухо Hermes Desktop должно быть ВЫКЛЮЧЕНО: пока оно держит микрофон, `voice.record` от моста отвечает `{"status": "busy", "reason": "wake_owned"}`. Установщик ставит `wake_word.enabled: false`. Кроме того, в сессии нужен `/voice on` (иначе код 4015).
- Проверено на синтезированной речи (edge-tts Dmitry/Svetlana, SAPI Irina, 20 записей): «эй гермес» 5/5, «гермес стоп» 3/3, ловушек 0/11. «Хей, Гермес» не ловится (модель слышит «все гермес»). Тесты моста: 152 passed, 2 skipped.
- Автозапуск моста: задача планировщика `HermesDesk` (при входе), `conhost.exe --headless python.exe -m hermes_desk.app` (`install.register_logon_task`). Под `pythonw.exe` и под WScript-скриптом из автозагрузки (`Run …, 0` и `7`) PortAudio получает `MME error 11` на любом микрофоне, причём и после переинициализации. Из планировщика с консолью микрофон открывается. Причина не выяснена; `HermesDesk.vbs` удалён. Процессы, которые запускает агент Hermes, тоже получают `MME error 11`: проверять микрофон нужно через задачу планировщика.
- STT Hermes: `stt.local.language: ru` (при автоопределении whisper `base` выбирал `en` и выбрасывал русскую речь как галлюцинацию). `wake_word.enabled: false`. Резерв `config.yaml.bak-before-ru-stt`.

## Экран «Диспетчер» и несколько сессий (2026-12-01, прошивка 0.3.0)
- Макет: `sketches/002-screen-redesign/index.html` (пользователь выбрал вариант B). Прошивка: `firmware/main/ui.c` - шапка с живым индикатором (спиннер, пульс по уровню микрофона, полосы речи, дыхание в простое), название сессии, шаги «действие · деталь», волна микрофона, список сессий внизу (если их ≥ 2). Анимации - `lv_timer` 40 мс.
- Протокол: новые поля `title` и `sess`, `feed.tool` теперь действие человеческим языком (`bridge/hermes_desk/humanize.py`, деталь из поля `context` события `tool.start`), строка до 3072 байт. Уровень микрофона прошивка считает сама (`audio_level` в `audio_logic.c`, `audio_io_mic_level`).
- Мост следит за всеми видимыми сессиями (до 4): `session.resume` на одном соединении подписывает сразу на несколько сессий (проверено: события первой сессии идут и после resume других). Фокус (`choose_session`: идущая, иначе свежая; статус хода в `active_list` - `working`) получает голос и тап; остальные - строки списка. Сессии без названия подписаны первой фразой пользователя из истории.

## prompt.submit требует submission_id (2026-12-01)
- Владелец сессии (`gateway/session_controls.py::submission`) принимает `prompt.submit` только с `submission_id` (или `input_id`), иначе `4001 invalid_params`. До этого исправления ни одна голосовая команда моста не доходила до чата (в логе: `prompt.submit refused: invalid_params`). `Gateway.submit` шлёт `hermes-desk-<uuid>`; на `permission_denied` (соединение не подписано на сессию) делает `session.resume` и повторяет с тем же id. Проверено на живом Hermes: заявка принята, ход завершён.

## Темы экрана: «Орб» и «Диспетчер» (2026-12-01, прошивка 0.4.0)
- `firmware/main/ui.c` выбирает тему по полю `theme` снимка; `ui_orb.c` - крупный орб (шрифты 16/20/40 px: `fonts/mono16.c`, `mono20b.c`, `mono40b.c` - только цифры и `:`, сделаны `npx lv_font_conv@latest`, у 1.5.2 нет `--lv-font-name`), `ui_list.c` - прежний «Диспетчер». Каждая тема в своём контейнере 320x240, свой `lv_timer`, неактивная не анимируется.
- Свайп влево/вправо (`input_feed_xy`, порог 70 px; ведущий палец не даёт hold) -> событие `swipe` -> мост листает `THEMES` и пишет выбор в `%LOCALAPPDATA%\HermesDesk\settings.json`; `--theme orb|list` задаёт явно. По умолчанию - орб.

## Звук «ответ готов» (2026-12-01)
- `bridge/hermes_desk/chime.py`: на `message.complete` любой видимой сессии мост играет на динамике платы тот же сигнал, что Hermes Desktop (`apps/desktop/src/lib/completion-sound.ts`). 14 вариантов отрендерены из исходника Desktop (типы убраны `node` `module.stripTypeScriptTypes`, рендер `OfflineAudioContext` в браузере по той же цепочке ФНЧ 3.8 кГц + реверб) в `hermes_desk/sounds/chime_NN.wav` (16 кГц, пик приведён к 0.6: у Desktop около -30 дБ, на динамике платы не слышно).
- Вариант: `python -m hermes_desk.app --chime N` (1 - по умолчанию, как в Desktop; 0 - выкл). Выбор в настройках Desktop мост не читает: он хранится в localStorage окна.
- Проверено: воспроизведение на «Динамики (Hermes Desk)» через MME из задачи планировщика.

## Подтверждения: живой пробник (2026-12-01)
- `bridge/tools/probe_approval.py` (Python из venv Hermes) создаёт скрытую сессию, просит агента выполнить `osascript …`, отвечает `deny` через `approval.respond {session_id, execution_generation, prompt_id, choice}` и ждёт `approval.settled` + `message.complete`. Прошёл на живом gateway, кадры в `protocol/samples/gateway/approval.json`.
- Приманка именно `osascript`: при `approvals.mode: smart` судья-LLM сам одобряет `rm -rf` и человека не спрашивает, а osascript всегда manual-only. На Windows его нет, так что «да» ничего не сделает.
- В `protocol/samples/` верхнего уровня лежат только снимки для платы (их перебирают `test_snapshot.py`/`test_simulator.py` по `*.json`). Кадры шлюза кладите в `protocol/samples/gateway/`.
- Живая проверка моста целиком: `.venv\Scripts\python.exe bridge/tools/live_ask_e2e.py [--choice once]` - своя скрытая сессия, карточка в снимке, `choose` с «платы», ответ шлюзу. Скрытые сессии не попадают в `session.active_list`, скрипт дописывает её в список моста сам.
- Терминал агента Hermes на этой машине: каждая команда возвращала exit 2 `bash: -c: line ~70: unexpected EOF`. Обёртка Hermes длиннее ~8 КБ (её раздувают переменные плагина `orca-status`), Git Bash обрезает `-c`. Исправлено локально в Hermes (`tools/environments/local.py`: длинный скрипт идёт через файл), патч с тестом - `docs/hermes-patches/windows-bash-c-limit.patch`; действует после перезапуска gateway, после обновления Hermes проверить, не слетел ли.

## Карточка подтверждения на плате (2026-12-02, прошивка 0.5.0)
- `firmware/main/ui_ask.c` (вид), `ask_logic.c` (кнопки и «одно касание - один ответ», хост-тесты), `proto.c` (`ask`, `hd_format_choose`). Шить: `bridge\tools\flash.py` в фоне + человек жмёт RST; после прошивки переткнуть кабель; мост перезапускать через задачу планировщика `HermesDesk` (Stop/Start + убить процессы `-m hermes_desk.app`).
- Живой тест на железе: попросить агента в чате Desktop выполнить `osascript -e 'tell application "Notes" to quit saving no'` (всегда спрашивает человека, на Windows безвреден), карточка - на плате. В `bridge.log` строки `approval … in …`, `device answered … 'once'|'deny'`, `approval.respond … -> resolved`; без `device answered` - ответили в Desktop.
- Фокус моста (исправлено 2026-12-02): `session.active_list` отдаёт статусы `waiting` (ход ждёт ответа человека), `working`, `starting`, `idle`; `last_active` - конец последнего хода, не живая активность. Раньше «занятыми» считались только `working/running`, и пока ход ждал ответа, фокус уходил на простаивающую сессию с более свежим `last_active` и возвращался (заголовок мигал). Теперь `choose_session`: waiting > working/starting > idle, идущий фокус держится против другой идущей сессии; среди простаивающих - самая свежая. Проверено на плате.

## Языки: английский и русский (2026-12-02, прошивка 0.6.0)
- Мост: `hermes_desk/i18n.py` (все свои строки, `tr(lang, key)`), `humanize.ACTIONS[lang]`, `Reducer(lang)`, `AskBook.lang`, `Bridge(lang=)`/`set_lang`. Язык: `--lang` > `settings.json` (`lang`) > первый из «Предпочитаемых языков» Windows (реестр `HKCU\Control Panel\International\User Profile\Languages`; у пользователя интерфейс Windows en-US, но первым стоит ru - поэтому не `GetUserDefaultUILanguage`). У пользователя в settings.json явно `"lang": "ru"`.
- Снимок несёт `lang` (`en`|`ru`, без поля - `ru`). Прошивка: `hd_strings.c/.h` (не `strings.h`: конфликт с системным `<strings.h>`), `hd_lang_set` в `ui_show`, язык в NVS (`hdesk/lang`, пишется только при смене); пусто - английский.
- Голосовые фразы по языку: `stopword.PHRASES[lang]`, модели `install.MODELS` (`vosk-model-small-en-us-0.15` скачана в `%LOCALAPPDATA%\HermesDesk\models`). Английские фразы на синтезе edge-tts (Guy, Jenny, Ryan): 21/21. Склейка «hey hermes stop» в потоке сначала даёт wake (как и по-русски).
- `install.hermes_home()`: HERMES_HOME > `%LOCALAPPDATA%\hermes` (если там config.yaml) > `~/.hermes`.
- Образцы: `protocol/samples/en/` - те же экраны по-английски (тесты проверяют, что набор совпадает). Рендер: `render.sh` пишет `/tmp/hd_screens/{ru,en}`; README - английские картинки в `docs/img/screens/`, русские в `docs/img/screens/ru/`.
- Исправлено попутно: однострочные метки LVGL с LONG_DOT/CLIP без высоты переносили текст на соседей (деталь шага, название сессии на карточке) - теперь `text()` задаёт высоту строки; подпись контекста в шапке «Диспетчера» обрезалась слева - `META_X 126`.
- Проверено на плате: без сохранённого языка «NO LINK TO PC»; после моста ru переткнули - «НЕТ СВЯЗИ С ПК»; `--lang en` - обе темы по-английски, карточка ALLOW? и Deny с платы -> `deny` -> resolved.

## Что осталось
1. Проверить «Эй, Гермес» вживую (мост запускает человек, ухо Hermes выключено, `/voice on`); записать живые фикстуры `stop_ru.wav`/`speech_ru.wav`.
2. Сделать «Динамики (Hermes Desk)» устройством вывода (озвучка Hermes идёт на устройство по умолчанию).
3. Замерить эхо динамик-микрофон и решить, нужен ли AEC; проверить стоп-фразу «Гермес, стоп» (Vosk) на живых записях.
4. Автозапуск моста (`hermes_desk.install`, после согласия пользователя).
5. Сверить размеры корпуса штангенциркулем; записать живой трейс для теста.
6. Мелочи: блокирующая запись и `comports` на event loop, диапазон кириллицы шире глифов шрифта, `_pending_task` не истекает, обрезка подписи контекста для моделей с 1M токенов.
7. Подтверждения с устройства (approval/clarify через `approval.respond`): план `docs/superpowers/plans/2026-12-01-approvals.md`. Сделано и проверено на плате 2026-12-02 (прошивка 0.5.0): карточка, «Разрешить»/«Нет» с платы, ответ в Desktop гасит карточку. Не проверены на железе уточнения (`clarify`).
