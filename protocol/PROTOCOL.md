# Hermes Desk protocol: device ↔ bridge

Transport: USB CDC serial port. One message is one line of UTF-8 JSON terminated by `\n`. A line is at most
3072 bytes (the firmware accepts up to 4095). Every message carries `"v":1`; messages with another version are
dropped. Unknown fields are ignored.

## Bridge → device: snapshot

The bridge sends a **full** screen snapshot on every change and at least every 2 s. The firmware remembers
nothing about the conversation: the screen is drawn from the last snapshot. If no valid snapshot arrives for
5 s, the firmware shows "NO LINK TO PC".

| Field | Type | Rule |
|---|---|---|
| `v` | int | `1` |
| `state` | str | `idle`, `listening`, `working`, `speaking`, `stopped`, `error` |
| `ctx` | object or `null` | `{"used":int,"max":int,"pct":int 0..100}`; `null` — usage unknown, the screen shows "context —" |
| `task` | str | ≤ 31 chars, current task |
| `feed` | array ≤ 5 | `{"s":"ok"\|"err"\|"run","tool":str ≤ 16,"text":str ≤ 28}`, oldest first; `tool` is the action in plain words ("Editing file"), `text` is the detail ("ui.c") |
| `step` | int | current step number; 0 outside a turn |
| `elapsed` | int | seconds since the turn started |
| `text` | str | ≤ 240 chars: recognized speech (`listening`) or the answer (`speaking`) |
| `last` | str | ≤ 30 chars: result of the last turn (`idle`) or the reason (`error`, `stopped`) |
| `title` | str | ≤ 32 chars: title of the focused session (or the user's first phrase) |
| `sess` | array ≤ 4 | visible sessions, focus first: `{"t":str ≤ 20,"s":state,"a":str ≤ 16,"n":int,"sel":bool}`; `a` is the current action or "idle", `n` the step. The list is shown when there are ≥ 2 sessions |
| `theme` | str | `orb` (large animated orb) or `list` ("Dispatcher": steps and session list); anything else — `orb` |
| `lang` | str | language of the firmware's own labels: `en` or `ru`; missing or unknown — `ru` |
| `ask` | object, optional | an open request from the agent to the human; absent when there is none. See "Request card" |

Field history: `lang` — firmware 0.6.0; `ask` — 0.5.0; `theme` — 0.4.0; `title` and `sess` — 0.3.0. Older
firmware skips them as unknown fields. The firmware computes the microphone level for the "listening" wave itself.

**Language.** The bridge translates everything it writes itself (actions in `feed` and `sess`, card buttons,
hints in `last`); the firmware translates its fixed labels (state titles, hints, "NO LINK TO PC") from its own
table (`firmware/main/hd_strings.c`). The firmware stores the last `lang` in flash, so the "no link" screen after
power-on is in the right language; with nothing stored it is English. A missing `lang` means `ru` because bridges
before 0.6.0 spoke Russian only. Text from the agent and the user is passed as is.

Strings are already cleaned by the bridge: a single line without line breaks, only ASCII 0x20–0x7E, Cyrillic
U+0400–U+045F and `«»…—№`; anything else is replaced with `?`.

The context bar turns amber at `pct >= 80`.

## Request card (`ask`)

The agent needs permission (a dangerous command) or an answer to a clarifying question. While `ask` is present,
the card covers any theme; the "no link" screen (`state: error`) wins over the card.

| Field | Type | Rule |
|---|---|---|
| `id` | str | ≤ 40 chars, request id; the device returns it in `choose` |
| `kind` | str | `approval` or `clarify`; anything else — `approval` |
| `text` | str | ≤ 72 chars, the main line: the command (`approval`) or the question (`clarify`); 20 px font, up to 3 lines |
| `detail` | str | ≤ 120 chars, explanation; 16 px font, up to 4 lines (as many as fit above the buttons) |
| `choices` | array ≤ 3 | buttons left to right: `{"k":str ≤ 8,"t":str ≤ 20}`; `k` is what to return, `t` the label. Empty array: a card without buttons (answer only in Hermes Desktop) |

For `approval` the bridge sends only `once` ("Allow") and `deny` ("Deny"): permanent permissions are granted
only in Desktop. The `deny` button is red, the others green. Layout (reference: `bridge/hermes_desk/simulator.py`):
title "ALLOW?"/"QUESTION" and the session name at the top, full-width buttons at the bottom (y 186, height 46,
gap 8). On the card a short tap outside the buttons does nothing and a swipe does not switch themes; a long press
is still `hold` ("stop"). A tap counts for a button and slightly above it (12 px); the gap between buttons is split
in half. After a tap the firmware sends one `choose` per card and highlights the pressed button; the same card can
be tapped again after 4 s (if the bridge did not accept the answer and the card stayed).

The card disappears when the bridge stops sending `ask` (answered on the board or in Desktop, the turn ended,
timeout). An answer for a card that has already changed (`id` mismatch) is ignored by the bridge.

## Device → bridge: events

| Message | When |
|---|---|
| `{"v":1,"ev":"hello","fw":"0.6.0"}` | at start and when the port is opened |
| `{"v":1,"ev":"tap"}` | touch shorter than 0.8 s — "start listening" |
| `{"v":1,"ev":"hold"}` | press for 0.8 s — "stop" |
| `{"v":1,"ev":"swipe","dir":"left"\|"right"}` | finger moved horizontally by 70+ px — switch theme (the bridge remembers it in `settings.json`) |
| `{"v":1,"ev":"audio","mic":bool,"spk":bool}` | activity of the USB audio streams changed; at most 5 times/s |
| `{"v":1,"ev":"choose","id":str,"choice":str}` | tap on a card button: `id` from `ask.id`, `choice` is the button's `k` (firmware 0.5.0+) |

## Samples

`samples/*.json` — one snapshot per screen of the approved design (`ask.json` is the approval card), in Russian;
`samples/en/` — the same screens in English. Bridge and firmware tests use them, and so does the screen renderer
(`firmware/host/render/`). `samples/gateway/` holds recorded Hermes gateway frames (what the bridge receives and
answers), not snapshots; they are used by bridge tests.
