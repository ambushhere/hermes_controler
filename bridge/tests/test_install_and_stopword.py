import json
from pathlib import Path

import pytest

from hermes_desk import install
from hermes_desk.stopword import StopListener, pick_input_device

FIXTURES = Path(__file__).parent / "fixtures"


# ---- установщик ------------------------------------------------------------------
@pytest.fixture
def home(tmp_path):
    (tmp_path / ".hermes").mkdir()
    (tmp_path / ".hermes" / "config.yaml").write_text("model:\n  name: x\n", encoding="utf-8")
    return tmp_path


def run_install(home, **kw):
    calls = []
    install.configure_hermes(home / ".hermes", run=lambda args: calls.append(args) or 0, **kw)
    return calls


def test_install_backs_up_config_once(home):
    run_install(home)
    backup = home / ".hermes" / "config.yaml.hermes-desk.bak"
    assert backup.read_text(encoding="utf-8") == "model:\n  name: x\n"
    (home / ".hermes" / "config.yaml").write_text("changed: true\n", encoding="utf-8")
    run_install(home)
    assert backup.read_text(encoding="utf-8") == "model:\n  name: x\n"      # вторая установка не затирает копию


def test_install_sets_expected_keys(home):
    calls = run_install(home)
    pairs = {(c[-2], c[-1]) for c in calls}
    assert all(c[:2] == ["config", "set"] for c in calls)
    assert {("wake_word.enabled", "true"), ("wake_word.surface", "gui"),
            ("wake_word.input_device", "Hermes Desk"), ("wake_word.start_new_session", "false")} <= pairs


def test_install_stops_on_failed_config_set(home):
    with pytest.raises(RuntimeError):
        install.configure_hermes(home / ".hermes", run=lambda args: 1)


def test_install_without_config_refuses(tmp_path):
    with pytest.raises(FileNotFoundError):
        install.configure_hermes(tmp_path / ".hermes", run=lambda args: 0)


def test_uninstall_restores_config(home):
    run_install(home)
    (home / ".hermes" / "config.yaml").write_text("wake_word:\n  enabled: true\n", encoding="utf-8")
    install.restore_hermes(home / ".hermes")
    assert (home / ".hermes" / "config.yaml").read_text(encoding="utf-8") == "model:\n  name: x\n"
    assert not (home / ".hermes" / "config.yaml.hermes-desk.bak").exists()


def test_uninstall_without_backup_is_noop(home):
    install.restore_hermes(home / ".hermes")
    assert (home / ".hermes" / "config.yaml").read_text(encoding="utf-8") == "model:\n  name: x\n"


def test_startup_shortcut_points_at_hermes_python(tmp_path):
    path = install.write_startup_script(tmp_path, python=Path(r"C:\h\python.exe"), bridge_dir=Path(r"C:\proj\bridge"))
    text = path.read_text(encoding="utf-8")
    assert path.suffix == ".vbs" and r"C:\h\python.exe" in text and "hermes_desk.app" in text


# ---- стоп-фраза ------------------------------------------------------------------
class FakeRecognizer:
    """Отдаёт заранее заданные результаты по одному на каждый вызов AcceptWaveform."""

    def __init__(self, results):
        self.results = list(results)
        self.current = ""

    def AcceptWaveform(self, data):
        self.current = self.results.pop(0) if self.results else ""
        return bool(self.current)

    def Result(self):
        return json.dumps({"text": self.current})

    def PartialResult(self):
        return json.dumps({"partial": ""})


def listener(results, now):
    return StopListener(recognizer=FakeRecognizer(results), clock=lambda: now[0])


def test_detects_phrase():
    now = [0.0]
    stop = listener(["гермес стоп"], now)
    assert stop.feed(b"\0" * 3200) is True


def test_ignores_other_speech():
    now = [0.0]
    stop = listener(["[unk]", "стоп", "гермес", ""], now)
    assert [stop.feed(b"\0" * 3200) for _ in range(4)] == [False, False, False, False]


def test_phrase_inside_longer_utterance():
    now = [0.0]
    assert listener(["[unk] гермес стоп [unk]"], now).feed(b"\0" * 3200) is True


def test_cooldown():
    now = [0.0]
    stop = listener(["гермес стоп", "гермес стоп", "гермес стоп"], now)
    assert stop.feed(b"\0" * 3200) is True
    now[0] = 1.0
    assert stop.feed(b"\0" * 3200) is False
    now[0] = 2.1
    assert stop.feed(b"\0" * 3200) is True


def test_empty_chunk_is_ignored():
    now = [0.0]
    assert listener(["гермес стоп"], now).feed(b"") is False


@pytest.mark.skipif(not (FIXTURES / "stop_ru.wav").exists(), reason="запись голоса владельца ещё не сделана")
def test_real_recordings():
    import wave

    def count(name):
        stop = StopListener.from_model(install.model_dir())
        hits = 0
        with wave.open(str(FIXTURES / name)) as wav:
            assert wav.getframerate() == 16000 and wav.getnchannels() == 1
            while chunk := wav.readframes(1600):
                hits += stop.feed(chunk)
        return hits

    assert count("stop_ru.wav") == 3
    assert count("speech_ru.wav") == 0


class StickyRecognizer:
    """Частичный результат держится, пока не вызван Reset (как в настоящем Vosk без паузы в речи)."""

    def __init__(self):
        self.partial, self.resets = "гермес стоп", 0

    def AcceptWaveform(self, data):
        return False

    def PartialResult(self):
        return json.dumps({"partial": self.partial})

    def Result(self):
        return json.dumps({"text": ""})

    def Reset(self):
        self.partial, self.resets = "", self.resets + 1


def test_partial_hit_resets_recognizer_so_it_fires_once():
    now, rec = [0.0], StickyRecognizer()
    stop = StopListener(recognizer=rec, clock=lambda: now[0])
    assert stop.feed(b"\0" * 3200) is True
    now[0] = 2.5
    assert stop.feed(b"\0" * 3200) is False and rec.resets == 1


def test_pick_input_device_prefers_mme_and_needs_input_channels():
    devices = [dict(name="Microphone (Hermes Desk)", max_input_channels=1, hostapi=1),
               dict(name="Microphone (Hermes Desk)", max_input_channels=1, hostapi=0),
               dict(name="Speakers (Hermes Desk)", max_input_channels=0, hostapi=0),
               dict(name="Other mic", max_input_channels=2, hostapi=0)]
    hostapis = [{"name": "MME"}, {"name": "Windows DirectSound"}]
    assert pick_input_device(devices, hostapis, "Hermes Desk") == 1
    assert pick_input_device(devices, hostapis, "no such") is None
