import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from nova import __main__ as cli
from nova.automation import Automation, PendingAction
from nova.orchestrator import reply
from nova.models import ModelManager
from nova.settings import Settings


@pytest.mark.parametrize("stage", ["generation", "recording", "speech", "confirmed"])
def test_cli_interrupt_returns_to_prompt_clears_pending(monkeypatch, capsys, stage):
    models = ModelManager(Settings(allow_web=True, allow_cloud=True))
    models.chat = Mock()
    models.chat.generate.return_value = "Synthetic reply."
    voice = Mock()
    preview = "Search the web for comets"
    if stage == "generation":
        models.chat.generate.side_effect = KeyboardInterrupt
        command = "hello"
    elif stage == "recording":
        voice.listen.side_effect = KeyboardInterrupt
        command = "/listen"
    elif stage == "speech":
        voice.say.side_effect = [None, KeyboardInterrupt]
        command = "Search the web for eclipses"
    else:
        monkeypatch.setattr(Automation, "request", Mock(
            return_value=(reply("Preview close", followup=True), PendingAction("close", "editor")),
        ))
        monkeypatch.setattr(Automation, "execute", Mock(side_effect=KeyboardInterrupt))
        preview = "close editor"
        command = "/confirm"

    monkeypatch.setattr(cli, "load_settings", Mock(return_value=models.settings))
    monkeypatch.setattr(cli, "ModelManager", Mock(return_value=models))
    monkeypatch.setattr(cli, "VoiceIO", Mock(return_value=voice))
    monkeypatch.setattr(sys, "argv", ["nova", "--voice"])
    console = Mock(side_effect=[preview, command, "/confirm", KeyboardInterrupt])
    monkeypatch.setattr("builtins.input", console)
    cli.main()

    output = capsys.readouterr().out
    assert console.call_count == 4
    assert "No pending query" in output
    if stage == "confirmed":
        assert "Outcome unknown" in output and "cancelled" not in output


def test_interrupted_generation_never_saves_to_memory(monkeypatch):
    from nova.chat import ChatSession

    models = ModelManager(Settings())
    models.chat = Mock()
    models.chat.generate.side_effect = KeyboardInterrupt
    session = ChatSession(models)
    session.memory = Mock()
    session.memory.retrieve_relevant.return_value = []
    before = session.history.copy()
    with pytest.raises(KeyboardInterrupt):
        session.respond("Hello")
    assert session.history == before
    session.memory.store_turn.assert_not_called()


def test_piper_playback_aborts_and_uses_short_blocks(monkeypatch):
    import importlib

    # Stub optional audio modules so the test needs neither a model nor a device.
    class Stream:
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            pass

    stream = Stream()
    stream.write = Mock(side_effect=[None, KeyboardInterrupt])
    stream.abort = Mock()
    monkeypatch.setitem(sys.modules, "numpy", SimpleNamespace())
    monkeypatch.setitem(sys.modules, "sounddevice", SimpleNamespace(OutputStream=Mock(return_value=stream)))
    monkeypatch.setitem(sys.modules, "piper", SimpleNamespace(PiperVoice=Mock()))
    monkeypatch.setitem(sys.modules, "piper.config", SimpleNamespace(SynthesisConfig=Mock()))
    spec = importlib.util.find_spec("voice.tts")
    tts = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tts)
    voice = object.__new__(tts.TextToSpeech)
    voice.sample_rate = 16000
    voice.audio_chunks = Mock(return_value=iter([list(range(1000))]))

    with pytest.raises(KeyboardInterrupt):
        voice.speak_stream("Synthetic text.")
    assert [len(args.args[0]) for args in stream.write.call_args_list] == [320, 320]
    stream.abort.assert_called_once()


def test_windows_generation_wait_closes_client_on_interrupt(monkeypatch):
    from threading import Event

    from nova import ollama

    started, closed = Event(), Event()
    client = Mock()
    client.close.side_effect = closed.set
    monkeypatch.setattr(ollama.httpx, "Client", Mock(return_value=client))
    chat = ollama.LocalChat(Settings())

    def wait_for_client(_messages, *, client):
        started.set()
        assert closed.wait(timeout=3)
        return "late reply"

    chat._collect_reply = wait_for_client

    class InterruptedQueue(ollama.Queue):
        def get(self, **_kwargs):
            assert started.wait(timeout=3)
            raise KeyboardInterrupt

    monkeypatch.setattr(ollama, "Queue", InterruptedQueue)
    with pytest.raises(KeyboardInterrupt):
        chat._generate_windows([])
    client.close.assert_called_once()


@pytest.mark.parametrize("command, transcript", [("/listen", ""), ("record", "/confirm")])
def test_record_attempt_expires_previous_approval(monkeypatch, capsys, command, transcript):
    from nova.orchestrator import Orchestrator

    research = Mock(return_value=reply("Unexpected dispatch"))
    monkeypatch.setattr(Orchestrator, "_research", research)
    monkeypatch.setattr(cli, "load_settings", lambda _: Settings(allow_cloud=True, allow_web=True))
    monkeypatch.setattr(cli.VoiceIO, "listen", lambda self: transcript)
    monkeypatch.setattr(sys, "argv", ["nova", "--text"])
    monkeypatch.setattr("builtins.input", Mock(side_effect=["latest news", command, "/confirm", "/exit"]))
    cli.main()
    research.assert_not_called()
    assert "No pending" in capsys.readouterr().out


def test_startup_distinguishes_independent_stores(monkeypatch, capsys):
    settings = Settings(activity_enabled=True, profile_enabled=True)
    monkeypatch.setattr(cli, "load_settings", lambda _: settings)
    monkeypatch.setattr(sys, "argv", ["nova", "--no-memory"])
    monkeypatch.setattr("builtins.input", lambda _: "/exit")
    cli.main()
    output = capsys.readouterr().out.casefold()
    assert "memory: off" in output and "activity: on" in output and "profile: on" in output
    assert "no persistent memory" not in output
