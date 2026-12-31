import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from nova import __main__ as cli
from nova.authorization import Invocation, Operation, StepPreview
from nova.automation import Automation
from nova.models import ModelManager
from nova.orchestrator import reply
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
        executor = Mock(side_effect=KeyboardInterrupt)
        operation = Operation(
            "automation", "close",
            (Invocation(StepPreview("editor", "Request window closure."), executor, ()),),
            lambda: None,
        )
        monkeypatch.setattr(Automation, "request", Mock(
            return_value=(reply("Preview close", followup=True), operation),
        ))
        preview = "close editor"
        command = "/confirm"

    monkeypatch.setattr(cli, "load_settings", Mock(return_value=models.settings))
    monkeypatch.setattr(cli, "ModelManager", Mock(return_value=models))
    monkeypatch.setattr(cli, "VoiceIO", Mock(return_value=voice))
    monkeypatch.setattr(sys, "argv", ["nova", "--voice"])
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    console = Mock(side_effect=[preview, command, "/confirm", KeyboardInterrupt])
    monkeypatch.setattr("builtins.input", console)
    cli.main()

    output = capsys.readouterr().out
    assert console.call_count == 4
    assert "No pending query" in output
    if stage == "confirmed":
        assert "Outcome unknown" in output and "cancelled" not in output
        executor.assert_called_once()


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

    def wait_for_client(_messages, *, client, _local_client):
        assert _local_client is True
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


def test_windows_direct_stream_closes_owned_client_if_model_check_is_interrupted(monkeypatch):
    from threading import Event
    from nova import ollama

    started, closed = Event(), Event()
    client = Mock()
    client.close.side_effect = closed.set

    def blocked(*_args, **_kwargs):
        started.set()
        assert closed.wait(timeout=3)
        return ollama.httpx.Response(200, json={"details": {"family": "gemma2"}})

    class InterruptedQueue(ollama.Queue):
        def get(self, **_kwargs):
            assert started.wait(timeout=3)
            raise KeyboardInterrupt

    client.post.side_effect = blocked
    monkeypatch.setattr(ollama, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(ollama.httpx, "Client", Mock(return_value=client))
    monkeypatch.setattr(ollama, "Queue", InterruptedQueue)
    stream = ollama.LocalChat(Settings()).stream_generation([])
    with pytest.raises(KeyboardInterrupt):
        next(stream)
    client.close.assert_called_once_with()
    client.stream.assert_not_called()


def test_owned_stream_closes_client_and_response_on_interrupt(monkeypatch):
    from contextlib import contextmanager
    from nova import ollama

    closed = []
    client = Mock()
    client.post.return_value = ollama.httpx.Response(200, json={"details": {"family": "gemma2"}})

    class Response:
        is_success = True
        def iter_lines(self):
            yield '{"message":{"content":"partial"}}'
            raise KeyboardInterrupt

    @contextmanager
    def stream(*_args, **_kwargs):
        try:
            yield Response()
        finally:
            closed.append(True)

    client.stream.side_effect = stream
    monkeypatch.setattr(ollama, "os", SimpleNamespace(name="posix"))
    monkeypatch.setattr(ollama.httpx, "Client", Mock(return_value=client))
    chunks = ollama.LocalChat(Settings()).stream_generation([])
    assert next(chunks)["message"]["content"] == "partial"
    with pytest.raises(KeyboardInterrupt):
        next(chunks)
    assert closed == [True]
    client.close.assert_called_once_with()


def test_owned_stream_close_releases_response_and_client(monkeypatch):
    from contextlib import contextmanager
    from nova import ollama

    closed = []
    client = Mock()
    client.post.return_value = ollama.httpx.Response(200, json={"details": {"family": "gemma2"}})

    class Response:
        is_success = True
        def iter_lines(self):
            yield '{"message":{"content":"partial"}}'
            yield '{"done":true}'

    @contextmanager
    def stream(*_args, **_kwargs):
        try:
            yield Response()
        finally:
            closed.append(True)

    client.stream.side_effect = stream
    monkeypatch.setattr(ollama, "os", SimpleNamespace(name="posix"))
    monkeypatch.setattr(ollama.httpx, "Client", Mock(return_value=client))
    chunks = ollama.LocalChat(Settings()).stream_generation([])
    assert next(chunks)["message"]["content"] == "partial"
    chunks.close()
    assert closed == [True]
    client.close.assert_called_once_with()


@pytest.mark.parametrize("command, transcript", [("/listen", ""), ("record", "/confirm")])
def test_record_attempt_expires_previous_approval(monkeypatch, capsys, command, transcript, provider_wire):
    monkeypatch.setenv("GEMINI_API_KEY", "synthetic-interruption-test-key")
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    attempts = provider_wire(lambda _: pytest.fail("recording approved an outbound request"))
    monkeypatch.setattr(cli, "load_settings", lambda _: Settings(allow_cloud=True, allow_web=True))
    monkeypatch.setattr(cli.VoiceIO, "listen", lambda self: transcript)
    monkeypatch.setattr(sys, "argv", ["nova", "--text"])
    monkeypatch.setattr("builtins.input", Mock(side_effect=["latest news", command, "/confirm", "/exit"]))
    cli.main()
    assert not attempts
    output = capsys.readouterr().out
    assert "Provider = Gemini" in output and "No pending" in output


def test_startup_distinguishes_independent_stores(monkeypatch, capsys):
    settings = Settings(activity_enabled=True, profile_enabled=True)
    monkeypatch.setattr(cli, "load_settings", lambda _: settings)
    monkeypatch.setattr(sys, "argv", ["nova", "--no-memory"])
    monkeypatch.setattr("builtins.input", lambda _: "/exit")
    cli.main()
    output = capsys.readouterr().out.casefold()
    assert "memory: off" in output and "activity: on" in output and "profile: on" in output
    assert "no persistent memory" not in output


@pytest.mark.parametrize("operation", ["classify", "source", "embed", "coding"])
def test_nonstreaming_windows_requests_can_be_interrupted(monkeypatch, operation):
    from threading import Event
    from nova import ollama

    started, closed = Event(), Event()
    client = Mock()
    client.close.side_effect = closed.set

    def blocked(*args, **kwargs):
        started.set()
        assert closed.wait(timeout=3)
        return ollama.httpx.Response(200, json={})

    class InterruptedQueue(ollama.Queue):
        def get(self, **kwargs):
            assert started.wait(timeout=3)
            raise KeyboardInterrupt

    monkeypatch.setattr(ollama, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(ollama, "_check_local", lambda model: {})
    monkeypatch.setattr(ollama.httpx, "Client", Mock(return_value=client))
    monkeypatch.setattr(ollama.httpx, "post", Mock(side_effect=AssertionError("blocking request")))
    monkeypatch.setattr(ollama, "Queue", InterruptedQueue)
    client.post.side_effect = blocked
    chat = ollama.LocalChat(Settings())
    calls = {
        "classify": lambda: chat.is_conversational("hello"),
        "source": lambda: chat.select_source("quotes", 2),
        "embed": lambda: ollama.embed("query"),
        "coding": lambda: chat.propose_code([]),
    }
    with pytest.raises(KeyboardInterrupt):
        calls[operation]()
    client.close.assert_called_once()


@pytest.mark.parametrize("kind", ["edit", "preview", "approved"])
def test_voice_does_not_narrate_source_or_long_drafts(monkeypatch, capsys, kind, tmp_path):
    from nova.orchestrator import Orchestrator

    models = ModelManager(Settings(
        coding_workspace=str(tmp_path), allow_web=True, allow_cloud=True,
    ))
    models.chat = Mock()
    models.chat.propose_code.return_value = "PRIVATE_CODE"
    voice = Mock()
    monkeypatch.setattr(cli, "load_settings", lambda _: models.settings)
    monkeypatch.setattr(cli, "ModelManager", lambda _: models)
    monkeypatch.setattr(cli, "VoiceIO", lambda _: voice)
    monkeypatch.setattr(sys, "argv", ["nova", "--voice"])
    monkeypatch.setattr(Orchestrator, "_research", Mock(return_value=reply("PRIVATE_DRAFT " * 80)))
    inputs = ["/code app.py | write a sample"] if kind == "edit" else ["/draft sample"]
    if kind == "approved":
        inputs.append("/confirm")
    monkeypatch.setattr("builtins.input", Mock(side_effect=[*inputs, "/exit"]))
    cli.main()
    assert "PRIVATE_" in capsys.readouterr().out
    assert "PRIVATE_" not in str(voice.say.call_args_list)
    assert voice.say.called
