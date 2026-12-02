from hermes_desk.app import Bridge
from hermes_desk.chime import Chime, load, pick_output_device, sound_path


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def chime(clock=None, variant=1):
    played = []
    c = Chime(variant, player=lambda pcm, rate, dev: played.append((len(pcm), rate, dev)),
              clock=clock or Clock(), background=False)
    return c, played


def test_all_fourteen_desktop_variants_ship_as_16k_wav():
    for v in range(1, 15):
        pcm, rate = load(v)
        assert sound_path(v).exists() and rate == 16000 and 8000 < len(pcm) // 2 < 48000   # 0.5-3 с


def test_turn_done_plays_once_per_session_burst():
    clock = Clock()
    c, played = chime(clock)
    assert c.turn_done("a") is True and c.turn_done("a") is False      # повтор того же события
    assert c.turn_done("b") is True                                      # другая сессия звучит
    clock.t += 2.5
    assert c.turn_done("a") is True
    assert len(played) == 3 and played[0][1:] == (16000, "Hermes Desk")


def test_variant_zero_is_silent():
    c, played = chime(variant=0)
    assert c.turn_done("a") is False and played == []


def test_player_failure_does_not_raise():
    def boom(*a):
        raise OSError("no speaker")
    c = Chime(1, player=boom, background=False)
    assert c.turn_done("a") is True


def test_pick_output_prefers_mme_and_skips_inputs():
    devices = [{"name": "Микрофон (Hermes Desk)", "max_input_channels": 1, "max_output_channels": 0, "hostapi": 0},
               {"name": "Динамики (Hermes Desk)", "max_input_channels": 0, "max_output_channels": 1, "hostapi": 1},
               {"name": "Динамики (Hermes Desk)", "max_input_channels": 0, "max_output_channels": 1, "hostapi": 0}]
    apis = [{"name": "MME"}, {"name": "Windows WASAPI"}]
    assert pick_output_device(devices, apis, "Hermes Desk") == 2
    assert pick_output_device(devices, apis, "Nope") is None


class GW:
    prompts = {}


def test_bridge_chimes_for_focus_and_other_sessions():
    c, played = chime()
    b = Bridge(GW(), clock=lambda: 100.0)
    b.chime = c
    b.on_session("a")
    b.on_gateway_event("message.complete", {"text": "готово"})
    b.on_other_event("b", "message.complete", {"text": "тоже"})
    b.on_gateway_event("tool.start", {"tool_id": "1", "name": "patch"})
    assert len(played) == 2


def test_attention_is_double_chime_once_per_session_burst():
    clock = Clock()
    c, played = chime(clock)
    pcm, _ = load(1)
    assert c.attention("a") is True and c.attention("a") is False
    assert c.turn_done("a") is True                       # «готово» и «нужен ты» не глушат друг друга
    assert played[0][0] > 2 * len(pcm) and played[1][0] == len(pcm)
