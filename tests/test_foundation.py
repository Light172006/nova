import subprocess
import sys

import pytest
from pydantic import ValidationError

from nova import models
from nova.chat import ChatSession
from nova.models import ModelError, ModelManager
from nova.settings import ROOT, Settings, load_settings


def test_example_matches_safe_defaults():
    config = load_settings(ROOT / "config/config.example.yaml")
    assert config == Settings()
    assert not (config.allow_downloads or config.allow_web or config.allow_cloud)


@pytest.mark.parametrize("yaml", ["allow_cloud: 'false'", "allow_clouds: true", "max_new_tokens: 0"])
def test_invalid_config_rejected(tmp_path, yaml):
    path = tmp_path / "bad.yaml"
    path.write_text(yaml)
    with pytest.raises(ValidationError):
        load_settings(path)


def test_missing_explicit_file_is_an_error(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_settings(tmp_path / "missing.yaml")


def test_text_startup_without_optional_imports(tmp_path):
    config = tmp_path / "test.yaml"
    config.write_text("local_model: local-test")
    code = """
import sys
from nova.__main__ import main
main()
assert not {'torch','transformers','sounddevice','chromadb','langchain','piper'} & sys.modules.keys()
"""
    proc = subprocess.run(
        [sys.executable, "-c", code, "--text", "--config", str(config)],
        input="/reset\n/exit\n", text=True, capture_output=True, check=True, timeout=15,
    )
    assert "local-test" in proc.stdout and "Session cleared" in proc.stdout


@pytest.mark.parametrize("cloud,web", [(False, False), (False, True), (True, False)])
def test_permissions_are_independent(cloud, web, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "dummy")
    with pytest.raises(ModelError, match="allow_web"):
        ModelManager(Settings(allow_cloud=cloud, allow_web=web)).web


def test_web_key_required(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(ModelError, match="GEMINI_API_KEY"):
        ModelManager(Settings(allow_cloud=True, allow_web=True)).web


def test_local_session_reuses_model_and_keeps_recall_transient(monkeypatch):
    calls = []

    class Fake:
        def __init__(self, settings):
            calls.append(settings.local_model)

        def generate(self, messages):
            calls.append(messages[-1]["content"])
            return "reply"

    monkeypatch.setattr(models, "LocalChat", Fake)
    session = ChatSession(ModelManager(Settings(local_model="fake")))
    assert not calls
    assert session.respond("hello", recalled="context").result == "reply"
    assert session.history[-2]["content"] == "hello"
    session.reset()
    assert len(session.history) == 2
    assert session.respond("again").status == "success"
    assert calls == ["fake", "context\nhello", "again"]


def test_local_failure_does_not_fall_back_or_store_input(monkeypatch):
    def fail(settings):
        raise RuntimeError("sensitive")

    monkeypatch.setattr(models, "LocalChat", fail)
    monkeypatch.setattr(ModelManager, "web", property(lambda self: pytest.fail("cloud fallback")))
    session = ChatSession(ModelManager(Settings(allow_cloud=True, allow_web=True)))
    response = session.respond("private")
    assert response.status == "error" and "sensitive" not in response.result
    assert len(session.history) == 2
