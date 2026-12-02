"""Открытые запросы агента к человеку (подтверждения и уточнения) во всех видимых сессиях.

Шлюз шлёт подписчикам сессии `approval.request` / `clarify.request` и снимает их `*.settled`
(в том числе когда ответили в окне Desktop). Карточка на плате показывает самый старый открытый запрос.
Адресация точная: (session_id, prompt_id); «первый ожидающий» не угадывается.

Правила (план docs/superpowers/plans/2026-12-01-approvals.md):
- на плате только «Разрешить» (once) и «Нет» (deny); session/always - только в Desktop;
- уточнение с 1-3 вариантами (не multi_select) - кнопки с этими вариантами, иначе карточка без кнопок;
- `settled` по таймауту шлюз публикует лениво, поэтому карточка гаснет и сама: через timeout_s + запас.
Ничего не знает о сети и времени: время передаётся снаружи.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .i18n import tr
from .snapshot import ASK_CHOICES_MAX, ASK_ID_MAX, Ask, AskChoice

APPROVAL_KEYS = (("once", "allow"), ("deny", "deny"))       # кнопки слева направо: (ответ Hermes, строка i18n)
GRACE_S = 2.0
DEFAULT_TIMEOUT_S = 600.0                                     # если шлюз не сказал timeout_s


@dataclass
class OpenAsk:
    sid: str
    prompt_id: str
    kind: str                                   # approval | clarify
    generation: int | None                      # execution_generation самого запроса: с ним и отвечать
    text: str
    detail: str
    choices: list[tuple[str, str, str]]         # (key на проводе, надпись, значение для Hermes)
    expires_at: float
    busy: bool = False                          # ответ уже отправлен, ждём шлюз

    @property
    def wire_id(self) -> str:
        return self.prompt_id[:ASK_ID_MAX]

    def value(self, key) -> str | None:
        return next((value for k, _, value in self.choices if k == key), None)

    def to_ask(self) -> Ask:
        return Ask(self.wire_id, self.kind, self.text, self.detail,
                   [AskChoice(key, label) for key, label, _ in self.choices])


def _generation(payload: dict) -> int | None:
    value = payload.get("execution_generation")
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _str(value) -> str:
    return value if isinstance(value, str) else ""


def from_request(sid: str, kind: str, payload: dict, now: float, lang: str = "ru") -> OpenAsk | None:
    """Запрос шлюза -> карточка. None, если запрос неполный или не нашего вида."""
    if not isinstance(payload, dict) or not sid:
        return None
    kind = _str(payload.get("kind")) or kind
    prompt_id = _str(payload.get("prompt_id")) or _str(payload.get("request_id"))
    if kind not in ("approval", "clarify") or not prompt_id:
        return None
    offered = [c for c in payload.get("choices") or [] if isinstance(c, str)]
    if kind == "approval":
        text = _str(payload.get("command")) or _str(payload.get("description")) or tr(lang, "allow_action")
        detail = _str(payload.get("description")) if payload.get("command") else ""
        choices = [(key, tr(lang, label), key) for key, label in APPROVAL_KEYS if key in offered]
        if "deny" not in offered:          # без «Нет» карточка не имеет смысла: отвечать в Desktop
            choices = []
    else:
        text = _str(payload.get("question")) or tr(lang, "agent_waits")
        detail = ""
        if offered and len(offered) <= ASK_CHOICES_MAX and not payload.get("multi_select"):
            choices = [(str(i + 1), label, label) for i, label in enumerate(offered)]
        else:
            choices = []
    if not choices:
        detail = (detail + " · " if detail else "") + tr(lang, "answer_in_desktop")
    timeout = payload.get("timeout_s")
    timeout = float(timeout) if isinstance(timeout, (int, float)) and not isinstance(timeout, bool) and timeout > 0 \
        else DEFAULT_TIMEOUT_S
    return OpenAsk(sid, prompt_id, kind, _generation(payload), text, detail, choices, now + timeout + GRACE_S)


@dataclass
class AskBook:
    _open: list[OpenAsk] = field(default_factory=list)       # в порядке прихода
    lang: str = "ru"

    def add(self, sid: str, kind: str, payload: dict, now: float) -> OpenAsk | None:
        """Запомнить запрос. Возвращает карточку, если запрос новый (повтор при переподключении - None)."""
        ask = from_request(sid, kind, payload, now, self.lang)
        if ask is None or self.find(sid, ask.prompt_id) is not None:
            return None
        self._open.append(ask)
        return ask

    def find(self, sid: str, prompt_id: str) -> OpenAsk | None:
        return next((a for a in self._open if a.sid == sid and a.prompt_id == prompt_id), None)

    def settle(self, sid: str, payload) -> None:
        prompt_id = _str(payload.get("prompt_id")) if isinstance(payload, dict) else ""
        self._open = [a for a in self._open if not (a.sid == sid and a.prompt_id == prompt_id)]

    def remove(self, ask: OpenAsk) -> None:
        self._open = [a for a in self._open if a is not ask]

    def drop_session(self, sid: str) -> None:
        """Ход кончился или сессия ушла с экрана: её запросы больше не ждут ответа."""
        self._open = [a for a in self._open if a.sid != sid]

    def keep_sessions(self, sids) -> None:
        keep = set(sids)
        self._open = [a for a in self._open if a.sid in keep]

    def clear(self) -> None:
        self._open = []

    def current(self, now: float) -> OpenAsk | None:
        """Карточка на экране: самый старый ещё не истёкший запрос."""
        self._open = [a for a in self._open if now < a.expires_at]
        return self._open[0] if self._open else None

    def __len__(self) -> int:
        return len(self._open)
