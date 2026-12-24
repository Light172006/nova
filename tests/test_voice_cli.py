import sys
from types import SimpleNamespace

from nova import __main__ as cli
from nova.contracts import AgentResponse
from nova.settings import Settings
from nova.voice_io import VoiceIO


def run_cli(monkeypatch, inputs, options=("--voice",), transcript=""):
    voice = VoiceIO()
    spoken = []
    monkeypatch.setattr(voice, "listen", lambda: transcript)
    monkeypatch.setattr(voice, "say", spoken.append)
    monkeypatch.setattr(cli, "VoiceIO", lambda path: voice)
    monkeypatch.setattr(
        cli, "load_settings", lambda path: Settings(allow_web=True, allow_cloud=True)
    )
    monkeypatch.setattr(sys, "argv", ["nova", *options])
    monkeypatch.setattr("builtins.input", lambda prompt: next(inputs))
    cli.main()
    return spoken


def test_recording_routes_through_the_same_session(monkeypatch, capsys):
    from nova.models import ModelManager

    manager = ModelManager(Settings())
    manager.chat = SimpleNamespace(generate=lambda messages: "Nice to meet you.")
    monkeypatch.setattr(cli, "ModelManager", lambda settings: manager)
    spoken = run_cli(
        monkeypatch,
        iter(["My name is Alex.", "/listen", "/exit"]),
        transcript="What is my name?",
    )
    assert spoken == ["Nice to meet you.", "Your name is Alex."]
    assert "Heard: What is my name?" in capsys.readouterr().out


def test_spoken_confirmation_cannot_submit_web_query(monkeypatch, capsys):
    queries = []

    def research(runtime, query):
        queries.append(query)
        return AgentResponse[str](status="success", result="Result", needs_followup=False)

    monkeypatch.setattr(cli.Orchestrator, "_research", research)
    run_cli(
        monkeypatch,
        iter(["search the web for orchids", "/listen", "/cancel", "/exit"]),
        transcript="/confirm",
    )
    assert queries == []
    assert "Type slash commands" in capsys.readouterr().out


def test_text_mode_accepts_a_recording_without_speaking(monkeypatch, capsys):
    spoken = run_cli(
        monkeypatch, iter(["/listen", "/exit"]), options=("--text",), transcript="what time is it?"
    )
    assert not spoken
    assert "Heard: what time is it?" in capsys.readouterr().out


def test_missing_piper_assets_leave_typed_replies_visible(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(
        sys, "argv", ["nova", "--voice", "--voice-model", str(tmp_path / "missing.onnx")]
    )
    inputs = iter(["/time", "/date", "/exit"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(inputs))
    cli.main()
    output = capsys.readouterr().out
    assert output.count("Nova:") == 2
    assert "Piper .onnx" in output


def test_audio_failures_do_not_raise(monkeypatch, capsys, tmp_path):
    def broken(*args, **kwargs):
        raise RuntimeError("audio device unavailable")

    path = tmp_path / "voice.onnx"
    path.touch()
    (tmp_path / "voice.onnx.json").touch()
    monkeypatch.setitem(sys.modules, "voice.stt", SimpleNamespace(STT=broken))
    monkeypatch.setitem(sys.modules, "voice.tts", SimpleNamespace(TextToSpeech=broken))
    voice = VoiceIO(path)
    assert voice.listen() == ""
    voice.say("This reply is already visible.")
    output = capsys.readouterr().out
    assert "Could not record" in output and "Could not play" in output


def test_streaming_playback_keeps_source_links_in_terminal(monkeypatch, tmp_path):
    path = tmp_path / "voice.onnx"
    path.touch()
    (tmp_path / "voice.onnx.json").touch()
    spoken = []
    monkeypatch.setitem(
        sys.modules,
        "voice.tts",
        SimpleNamespace(TextToSpeech=lambda **kwargs: SimpleNamespace(speak_stream=spoken.append)),
    )
    VoiceIO(path).say("Summary\nCaveats: Sample only.\nSources\n[1] https://example.org")
    assert spoken == ["Summary\nCaveats: Sample only."]
