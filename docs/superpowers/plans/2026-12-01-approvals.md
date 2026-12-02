# Hermes Desk: подтверждения с устройства (approvals)

**Цель:** когда агенту нужно разрешение (опасная команда, MCP, vault) или ответ на уточнение, плата показывает карточку с крупными кнопками; тап отвечает в ту же сессию. Если ответили в окне Desktop, карточка исчезает.

Источник идеи: Hermes Familiar (`webdevtodayjason/hermes`, плагин в gateway, хук `pre_approval_request` + приватный `tools.approval.resolve_gateway_approval`). Мы делаем то же **через публичный протокол gateway в мосте**, без плагина и без перезапуска gateway.

## Что выяснено (по исходникам Hermes `a428f53`; проверка вживую — ниже)

- Подписчики сессии получают `approval.request` / `approval.settled` и `clarify.request` / `clarify.settled`. Payload: `prompt_id`, `choices` (подмножество `once|session|always|deny`), отредактированные `command`/`description` (`tui_gateway/server.py::_approval_request_payload`).
- Ответ: `approval.respond {session_id, execution_generation, prompt_id, choice}`; `clarify.respond {session_id, execution_generation, prompt_id, answer}` (`gateway/session_controls.py::respond`). Набор ключей проверяется **точно**: лишний или недостающий ключ -> `invalid_params`.
- `session.resume` при переподключении отдаёт ещё открытые запросы (`_open_requests`): перезапущенный мост может заново показать карточку.

## Проверено вживую (задача 0, 2026-12-01, Hermes `a428f53`)

Пробник `bridge/tools/probe_approval.py` (запуск Python-ом из venv Hermes) прошёл на живом gateway:
`approval.request` -> `approval.respond(deny)` -> `{"status":"resolved","prompt_id":…}` -> `approval.settled` ->
`tool.complete` (`is_error`, `status: blocked`) -> `message.complete`. Весь цикл около 5 с. Кадры: `protocol/samples/gateway/approval.json`,
фикстура `bridge/tests/fixtures/approval_deny_live.jsonl`, тесты `bridge/tests/test_approval_live.py`.

Уточнения к тому, что выше:
- Payload `approval.request`: `{kind:"approval", prompt_id, execution_generation, command, description, choices, timeout_s}`.
  `execution_generation` есть **в самом payload**: для ответа брать его, а не последнее запомненное.
- `timeout_s: 60` (`approvals.timeout`): плата должна успеть ответить за 60 с. Что приходит по таймауту, вживую не проверено.
- Для manual-only команд `choices` = `["once","deny"]` (без `session`/`always`).
- `approval.settled` приходит и на собственный ответ моста: payload `{prompt_id, execution_generation}`. Карточку гасить по нему.
- В режиме `approvals.mode: smart` судья-LLM сам одобрил `rm -rf` в scratch, вопрос человеку не пришёл. Надёжная приманка -
  `osascript …`: она в `SMART_MANUAL_ONLY_DESCRIPTIONS`, всегда спрашивает человека, а на Windows её нечем выполнить.
- `session.create` на `/api/ws` принимает только `CREATE_FIELDS` (`gateway/session_policy.py`) + `title`/`hidden`
  (`close_on_disconnect` -> `invalid_params`). Пробник создаёт скрытую сессию `source: tool` с одним и тем же названием,
  повторный запуск попадает в ту же сессию. `session.close` на `/api/ws` нет (`unknown_method`).
- По таймауту (проверено вживую): через ~69 с после `approval.request` (timeout 60) приходят `tool.complete` и
  `approval.settled`. Шлюз публикует `settled` лениво, поэтому мост гасит карточку и сам, через `timeout_s` + 2 с.
- Открытые запросы после переподключения приходят в поле **`prompts`** ответа `session.resume` (не `open_requests`:
  это другой слой, `tui_gateway`). Повторный ответ на закрытый запрос -> `{"status":"already_resolved"}`.
- `session.active_list` отдаёт только сессии Desktop (`source: local`). Скрытая сессия пробника (`source: tool`) в него не
  попадает, и мост на неё не подписывается; `bridge/tools/live_ask_e2e.py` дописывает её строку в список сам.
- Не проверено вживую: `clarify.request`/`clarify.respond`, ответ в окне Desktop (должен прийти `approval.settled`).

## Решения

- **Ruling:** только мост, без плагина Hermes. Стоимость: агент не может сам слать баннеры на плату (`desk_notify`) — это отдельный этап.
- **Ruling:** адресация точная: `session_id` + `prompt_id`. Никакого «взять первый ожидающий» (ошибка Familiar: при двух сессиях ответ уходит не туда).
- **Ruling:** на плате только `once` («Разрешить») и `deny` («Нет»); `session`/`always` — только в Desktop. Стоимость: постоянное разрешение с платы не выдать (безопасность важнее).
- **Ruling:** карточка подтверждения перекрывает любую тему (орб/диспетчер) и имеет приоритет над фокусом сессий: фокус переключается на сессию с запросом.
- `clarify`: на плате только «Ждёт ответа: <вопрос>» без ввода (если есть `choices` — до 3 кнопок; иначе отвечать в Desktop).

## Задачи

0. ✅ **(сделано 2026-12-01)** **Живой пробник** `bridge/tools/probe_approval.py`: подписаться на сессию, вызвать в ней команду, требующую подтверждения (например, попросить агента выполнить `rm` в scratch), поймать `approval.request`, ответить `deny` через `approval.respond`, увидеть `approval.settled` и `message.complete`. Записать реальный payload в `protocol/samples/` и фикстуру теста. **Без этого шага дальше не идти.**
1. ✅ **(сделано 2026-12-01)** **Протокол** (`protocol/PROTOCOL.md`, `samples/ask.json`): необязательное поле снимка `ask: {"id":str ≤ 40,"kind":"approval"|"clarify","text":str ≤ 120,"detail":str ≤ 240,"choices":[...] ≤ 3}`; событие девайса `{"v":1,"ev":"choose","id":str,"choice":str}`. Старая прошивка игнорирует `ask`.
2. ✅ **(сделано 2026-12-01)** **Мост:** reducer хранит открытые запросы по `(session_id, prompt_id)`, снимается по `*.settled`; `Gateway.respond_approval()` с точным набором ключей и `execution_generation`; обработка `choose` -> RPC; на `stale_generation` — `session.resume` и повтор. Звук-сигнал при новом запросе. Тесты в `bridge/tests/`.
### Как сделаны задачи 1-2 (отличия от текста задач)

- Поле `ask` (PROTOCOL.md, `samples/ask.json`): `text` ≤ 72 и `detail` ≤ 120 вместо 120/240: столько влезает
  на карточку 320x240 (3 строки по 20 px, 4 строки по 16 px над кнопками). `choices` - объекты `{"k","t"}`:
  плата возвращает `k`, а надпись `t` может быть любой (кириллица, обрезка), не ломая ответ.
- `approval`: `text` = команда, `detail` = описание. `clarify` с 1-3 вариантами (не `multi_select`) - кнопки `1..3`,
  мост отвечает текстом варианта; иначе кнопок нет, в `detail` «ответь в Hermes Desktop».
- Открытые запросы хранит не reducer, а `hermes_desk/asks.py` (`AskBook`): они нужны по всем видимым сессиям
  сразу. Снимаются по `*.settled`, `message.complete` сессии, уходу сессии из списка, потере шлюза, таймауту.
- «Фокус переключается на сессию с запросом» - только на экране (заголовок, отметка в списке). Голос и
  `prompt.submit` по-прежнему идут в сессию фокуса шлюза.
- `stale_generation`/`permission_denied` на ответ -> `session.resume`; если запрос ещё в `prompts` - повтор с его
  `execution_generation`, иначе карточка гаснет (запроса уже нет).
- Сигнал: тот же звук «готово» дважды подряд (`Chime.attention`), раз на запрос.
- Эталон раскладки карточки для прошивки - `simulator.py::_ask_layout` (в симуляторе клик по кнопке шлёт `choose`).
- Проверено вживую: `bridge/tools/live_ask_e2e.py` (мост целиком на живом gateway): карточка в снимке через
  ~0,4 с после `approval.request`, `choose` deny -> `approval.settled` за 0,1 с, команда `blocked`, карточка погасла;
  `once` -> команда одобрена (`approval: user`).

3. ✅ **(сделано 2026-12-02, прошивка 0.5.0)** **Прошивка:** `ui_ask.c` — карточка поверх темы (текст 20 px, деталь 16 px, две кнопки на всю ширину снизу), отправка `choose`; парсер `ask` в `proto.c` + хост-тесты.
4. ✅ **(сделано 2026-12-02)** **Проверка на железе:** вызвать подтверждение, ответить тапом на плате; ответить в Desktop — карточка гаснет. Прошивку на плату ставит человек (RST).

### Как сделаны задачи 3-4

- `proto.c`: разбор `ask` (`hd_ask_t` в снимке; без `id` карточки нет, кнопки без `k` отбрасываются, больше трёх -
  тоже), `hd_format_choose` (JSON-экранирование, 0 если не влезло). `ask_logic.c` (без LVGL): геометрия кнопок как в
  симуляторе, попадание с запасом 12 px сверху, «одно касание - один ответ» на карточку (повтор через 4 с).
  `input_feed_pt`/`input_press_point`: точка начала касания. `ui_ask.c`: карточка отдельным контейнером поверх
  тем, текст 20b до 3 строк, пояснение 16 до 4 строк, нажатая кнопка светлая, остальные гаснут. `ui.c`: пока есть
  `ask` (и не `error`), темы скрыты, но обновляются; «нет связи» убирает карточку. Свайп на карточке не шлётся.
- Хост-тесты: 195 проверок (было 145). Сборка Docker `espressif/idf:release-v5.4`, 48% раздела свободно.
- Проверено на плате (2026-12-02, мост из задачи планировщика): команда-приманка в чате Desktop -> карточка на плате;
  «Разрешить» на плате -> команда разрешена; «Нет» на плате -> `blocked` (ответ через 1,3 с после запроса);
  ответ в окне Desktop -> карточка на плате исчезла сразу.
- Не проверено на железе: `clarify` с вариантами, три кнопки, карточка без кнопок, повторное касание после отказа моста.
