# Hermes Desk

A small desk device for [Hermes Agent](https://hermes-agent.nousresearch.com) Desktop on Windows 11.
An **M5Stack CoreS3 SE** shows what the agent is doing right now (task, steps, context use, open sessions),
works as a USB headset (16 kHz mic + speaker) for Hermes voice, and lets you **approve or deny agent requests
with a tap on the screen**.

```
Hermes gateway (JSON-RPC/WebSocket) <-> bridge (Python, PC) <-> USB CDC, JSON lines <-> CoreS3 SE (ESP-IDF + LVGL)
```

- `bridge/` — Python bridge (`hermes_desk`). Attaches to Hermes sessions as a second viewer, turns gateway events
  into screen snapshots for the board, and turns taps into gateway calls.
- `firmware/` — ESP-IDF 5.4 firmware: LVGL screen (Cyrillic), touch, USB composite device (UAC2 audio + CDC serial).
- `protocol/` — device <-> bridge protocol v1 (`PROTOCOL.md`) and sample snapshots.
- `enclosure/` — parametric CadQuery enclosure (STL/STEP).
- `docs/` — design notes and stage plans (`docs/superpowers/plans/`).

The on-device UI and most internal docs are in Russian.

## Screens

Two themes, switched by a swipe on the device. **Orb** (default) — one big state indicator:

| Idle | Listening | Working | Speaking |
|---|---|---|---|
| <img src="docs/img/screens/idle-orb.png" width="200"> | <img src="docs/img/screens/listening-orb.png" width="200"> | <img src="docs/img/screens/working-orb.png" width="200"> | <img src="docs/img/screens/speaking-orb.png" width="200"> |

**Dispatcher** — task, step feed with human-readable actions, context bar and all open sessions:

| Working | Several sessions | Context almost full | Speaking |
|---|---|---|---|
| <img src="docs/img/screens/working-list.png" width="200"> | <img src="docs/img/screens/multi-list.png" width="200"> | <img src="docs/img/screens/ctx_warn-list.png" width="200"> | <img src="docs/img/screens/speaking-list.png" width="200"> |

Approval card (over either theme), interrupted turn, Hermes not responding, bridge not running:

| Approval | Stopped | Hermes down | No link to PC |
|---|---|---|---|
| <img src="docs/img/screens/ask-orb.png" width="200"> | <img src="docs/img/screens/stopped-orb.png" width="200"> | <img src="docs/img/screens/error-orb.png" width="200"> | <img src="docs/img/screens/no_link-orb.png" width="200"> |

These are renders of the actual firmware UI code (`firmware/main/ui_*.c` + LVGL 9.6) on a PC, fed with the
protocol samples from `protocol/samples/`: same code, fonts and 320×240 layout as on the device (not photos). Regenerate with
`wsl sh firmware/host/render/render.sh`, then `firmware/host/render/to_png.py` (see its docstring).

## Status (firmware 0.5.0)

| Feature | Status |
|---|---|
| Status screen: task, steps, context, session list; "Orb" and "Dispatcher" themes (swipe to switch) | works on hardware |
| Link with the bridge; tap = talk, long press = stop | works on hardware |
| USB speaker and microphone (UAC2 + CDC composite) | works on hardware |
| "Answer ready" chime on the board speaker (same sound as Hermes Desktop) | works on hardware |
| **Approvals from the device**: card on screen, Allow / Deny by tap, card clears when answered in Desktop | works on hardware |
| Clarify questions with options on the card | implemented and unit-tested, not yet tried on hardware |
| Russian wake phrase ("Эй, Гермес") via Vosk in the bridge | tested on synthesized speech only |
| Speaker -> mic echo (AEC), enclosure fit | not verified |

Tests: bridge — 219 passed, 2 skipped; firmware host tests — 195 checks (gcc + ASan/UBSan, no board needed).

## Flash the firmware

Prebuilt images are attached to each [GitHub release](../../releases). You need
[esptool](https://docs.espressif.com/projects/esptool/) (`pip install esptool`).

1. Put the board into the bootloader: **hold RST for 2–3 seconds** until the green LED blinks.
   A new COM port appears (USB `303A:1001`).
2. Flash the merged image:

   ```bash
   esptool --chip esp32s3 --port COMx --before no-reset --after no-reset write-flash 0x0 hermes_desk-merged.bin
   ```

   or the three separate images:

   ```bash
   esptool --chip esp32s3 --port COMx --before no-reset --after no-reset write-flash \
     --flash-mode dio --flash-size 16MB --flash-freq 80m \
     0x0 bootloader.bin 0x8000 partition-table.bin 0x10000 hermes_desk.bin
   ```

3. **Unplug and replug the USB cable** without pressing anything (otherwise the board stays in the bootloader).
   The firmware enumerates as `303A:4001` (serial `HD0001`): a COM port plus "Hermes Desk" microphone and speakers.

From a source checkout, `bridge\tools\flash.py` waits for the bootloader and flashes `firmware/build` for you.

## Build the firmware

Docker Desktop with ESP-IDF 5.4 (mount the project by **absolute** path):

```bash
docker run --rm -v "C:/path/to/hermes_controler/firmware:/project" -w /project espressif/idf:release-v5.4 idf.py build
```

Output: `firmware/build/hermes_desk.bin` plus `bootloader/` and `partition_table/`. A clean build takes ~10 minutes.

Logic tests without a board or ESP-IDF (gcc; on Windows via WSL):

```bash
wsl sh firmware/host/run_tests.sh
```

## Run the bridge

Python 3.11 (same as Hermes). Hermes Agent must be installed and its gateway running (Hermes Desktop open).

```bash
cd bridge
py -3.11 -m venv ..\.venv
..\.venv\Scripts\pip install -e .[voice,dev]
..\.venv\Scripts\python -m pytest
..\.venv\Scripts\python -m hermes_desk.app -v
```

Without a device:

```bash
..\.venv\Scripts\python -m hermes_desk.app --print      # snapshots as JSON lines
..\.venv\Scripts\python -m hermes_desk.app --simulate   # screen simulator
```

Useful options: `--theme orb|list`, `--chime N` (0 = off), `--no-stop-phrase`.

`python -m hermes_desk.install` sets up autostart (Task Scheduler task `HermesDesk`), downloads the Vosk model
(~45 MB) and changes Hermes voice settings (it backs up `config.yaml`; `--uninstall` reverts). Read it before
running. Then in Windows Settings -> System -> Sound -> Volume mixer, set Hermes input and output to "Hermes Desk".

### Approvals on the device

When the agent needs permission (e.g. for a dangerous command) or asks a clarifying question, the board chimes
twice and shows a card over the current screen. A tap on a button answers through the gateway
(`approval.respond` / `clarify.respond`); answering in Hermes Desktop instead clears the card. Swipes are ignored
while a card is shown; a long press still means "stop". Protocol: `protocol/PROTOCOL.md`, section «Карточка запроса».

## Hardware

| Item | Qty |
|---|---|
| M5Stack CoreS3 SE (K128-SE) | 1 |
| USB-C data cable, 1–1.5 m | 1 |
| Self-adhesive feet, Ø8 mm | 4 |
| Screws 2.2×6.5 mm (spare cover fixing) | 2 |

Enclosure: `python -m enclosure.build` writes STL/STEP to `enclosure/out/`. Print `gauge.stl` first to check the
fit, then `body.stl` and `cover.stl` (PLA/PETG, 0.2 mm layers, 20 % infill, no supports). CadQuery needs a short
venv path on Windows:

```bash
uv venv --python 3.11 %LOCALAPPDATA%\HermesDesk\cad-venv
uv pip install --python %LOCALAPPDATA%\HermesDesk\cad-venv\Scripts\python.exe cadquery pytest
%LOCALAPPDATA%\HermesDesk\cad-venv\Scripts\python.exe -m enclosure.build
```

## Known limitations

- Windows only (bridge paths, audio device names, Task Scheduler autostart).
- Hermes' built-in wake word understands English "hey hermes" only; the Russian phrase is handled by the bridge,
  and the Hermes Desktop "ear" must be off while the bridge records.
- PortAudio in the Hermes gateway enumerates audio devices once at start: restart the gateway after plugging in or
  reflashing the board.
- On Windows, Hermes' terminal tool breaks when its wrapper script exceeds Git Bash's ~8 KB `-c` limit;
  a fix is in `docs/hermes-patches/windows-bash-c-limit.patch`.
