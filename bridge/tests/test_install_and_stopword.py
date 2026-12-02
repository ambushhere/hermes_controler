import json
from pathlib import Path

import pytest

from hermes_desk import install
from hermes_desk.stopword import STOP, WAKE, PhraseListener, match_phrase, pick_input_device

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
    assert ("wake_word.enabled", "false") in pairs      # «Эй, Гермес» слушает мост; ухо Hermes заняло бы микрофон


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


def test_logon_task_runs_bridge_under_headless_console(tmp_path, monkeypatch):
    monkeypatch.setattr(install, "startup_dir", lambda: tmp_path)
    (tmp_path / install.STARTUP_NAME).write_text("old", encoding="utf-8")
    calls = []
    install.register_logon_task(Path(r"C:\h\python.exe"), Path(r"C:\proj\bridge"), run=lambda cmd, **kw: calls.append(cmd))
    script = calls[0][-1]
    assert "conhost.exe" in script and "--headless" in script and r'"C:\h\python.exe" -m hermes_desk.app' in script
    assert "pythonw" not in script and "-AtLogOn" in script and r"C:\proj\bridge" in script
    assert not (tmp_path / install.STARTUP_NAME).exists()      # старый .vbs убран, иначе два моста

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


def listener(results, now, **kw):
    return PhraseListener(recognizer=FakeRecognizer(results), clock=lambda: now[0], **kw)


CHUNK = b"\0" * 3200


def test_detects_stop_phrase():
    now = [0.0]
    assert listener(["гермес стоп"], now).feed(CHUNK) == STOP


def test_detects_wake_phrase():
    now = [0.0]
    assert listener(["эй гермес"], now).feed(CHUNK) == WAKE


def test_ignores_other_speech():
    now = [0.0]
    stop = listener(["[unk]", "стоп", "гермес", ""], now)
    assert [stop.feed(CHUNK) for _ in range(4)] == [None, None, None, None]


def test_phrase_inside_longer_utterance():
    now = [0.0]
    assert listener(["ну гермес стоп хватит"], now).feed(CHUNK) == STOP
    assert listener(["эй гермес открой мне почту"], now).feed(CHUNK) == WAKE


@pytest.mark.parametrize("text, expected", [
    # реальные ответы vosk-model-small-ru-0.22 на синтезированную речь (edge-tts и SAPI Irina)
    ("эй гермес", WAKE), ("эй гермес какая сегодня погода", WAKE), ("эй гермес открой мне почту", WAKE),
    ("гермес стоп", STOP), ("гермеса стоп хватит", STOP), ("эй гермес стоп", STOP),
    ("эй послушай это важно", None), ("эй кто там стоит у двери", None), ("эй гоша иди сюда", None),
    ("гермеса это древнегреческий бог торговли", None), ("я читал книгу про гермеса и зевса", None),
    ("гермес принёс письмо а потом остановился", None), ("стоп подожди я забыл ключи", None),
    ("германии и мексика играет в футбол", None), ("сегодня я купил новый контроллер", None),
    ("эйгермес", None), ("гермесстоп", None),
])
def test_match_phrase(text, expected):
    assert match_phrase(text) == expected


def test_disabled_phrase_is_not_reported():
    now = [0.0]
    assert listener(["эй гермес"], now, enabled=frozenset({STOP})).feed(CHUNK) is None


def test_cooldown():
    now = [0.0]
    stop = listener(["гермес стоп", "гермес стоп", "гермес стоп"], now)
    assert stop.feed(CHUNK) == STOP
    now[0] = 1.0
    assert stop.feed(CHUNK) is None
    now[0] = 2.1
    assert stop.feed(CHUNK) == STOP


def test_cooldown_is_per_phrase():
    now = [0.0]
    hear = listener(["эй гермес", "гермес стоп"], now)
    assert hear.feed(CHUNK) == WAKE and hear.feed(CHUNK) == STOP


def test_empty_chunk_is_ignored():
    now = [0.0]
    assert listener(["гермес стоп"], now).feed(b"") is None


@pytest.mark.skipif(not (FIXTURES / "stop_ru.wav").exists(), reason="запись голоса владельца ещё не сделана")
def test_real_recordings():
    import wave

    def count(name):
        stop = PhraseListener.from_model(install.model_dir())
        hits = 0
        with wave.open(str(FIXTURES / name)) as wav:
            assert wav.getframerate() == 16000 and wav.getnchannels() == 1
            while chunk := wav.readframes(1600):
                hits += stop.feed(chunk) == STOP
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
    stop = PhraseListener(recognizer=rec, clock=lambda: now[0])
    assert stop.feed(CHUNK) == STOP
    now[0] = 2.5
    assert stop.feed(CHUNK) is None and rec.resets == 1


def test_pick_input_device_prefers_mme_and_needs_input_channels():
    devices = [dict(name="Microphone (Hermes Desk)", max_input_channels=1, hostapi=1),
               dict(name="Microphone (Hermes Desk)", max_input_channels=1, hostapi=0),
               dict(name="Speakers (Hermes Desk)", max_input_channels=0, hostapi=0),
               dict(name="Other mic", max_input_channels=2, hostapi=0)]
    hostapis = [{"name": "MME"}, {"name": "Windows DirectSound"}]
    assert pick_input_device(devices, hostapis, "Hermes Desk") == 1
    assert pick_input_device(devices, hostapis, "no such") is None


def test_use_rate_rebuilds_recognizer_for_native_rate():
    made = []
    hear = PhraseListener(recognizer=FakeRecognizer([]), make_recognizer=lambda rate: made.append(rate) or FakeRecognizer(["эй гермес"]))
    hear._use_rate(16000)
    assert made == []                                   # 16 кГц - исходный распознаватель
    hear._use_rate(44100)
    assert made == [44100] and hear.feed(CHUNK) == WAKE


def test_settings_roundtrip_and_broken_file(tmp_path):
    path = tmp_path / "s" / "settings.json"
    assert install.load_settings(path) == {}
    install.save_settings({"theme": "list"}, path)
    assert install.load_settings(path) == {"theme": "list"}
    path.write_text("{oops", encoding="utf-8")
    assert install.load_settings(path) == {}


def test_model_per_language():
    assert install.model_dir("ru").name == "vosk-model-small-ru-0.22"
    assert install.model_dir("en").name == "vosk-model-small-en-us-0.15"
    assert install.model_dir("xx") == install.model_dir("en")


def test_english_install_keeps_tts_voice(tmp_path):
    home = tmp_path / "hermes"
    home.mkdir()
    (home / "config.yaml").write_text("a: 1\n")
    calls = []
    install.configure_hermes(home, run=lambda args: calls.append(args) or 0, lang="en")
    assert calls == [["config", "set", "wake_word.enabled", "false"]]


def test_hermes_home_prefers_env_then_localappdata(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "custom"))
    assert install.hermes_home() == tmp_path / "custom"
    monkeypatch.delenv("HERMES_HOME")
    (tmp_path / "hermes").mkdir()
    (tmp_path / "hermes" / "config.yaml").write_text("")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert install.hermes_home() == tmp_path / "hermes"
    (tmp_path / "hermes" / "config.yaml").unlink()
    assert install.hermes_home() == install.Path.home() / ".hermes"
