import subprocess
import sys
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from nova import chat
from nova.context import cost
from nova.models import ModelError, ModelManager
from nova.settings import Settings


def make_session(**options):
    models = ModelManager(Settings(**options))
    models.chat = Mock()
    models.chat.generate.return_value = "answer"
    return chat.ChatSession(models, persona=None)


def test_disabled_memory_never_opens(monkeypatch):
    monkeypatch.setattr(chat, "open_memory", lambda: pytest.fail("unexpected persistent store"))
    assert make_session().respond("hello").status == "success"


def test_recall_is_transient_and_reset_rotates_session(monkeypatch):
    store = Mock()
    store.retrieve_relevant.return_value = ["match"]
    store.format_context_block.return_value = "previous exchange"
    monkeypatch.setattr(chat, "open_memory", lambda: store)
    session = make_session(memory_enabled=True)
    first = session.session_id
    session.respond("hello")
    store.retrieve_relevant.assert_called_once_with(
        "hello", top_k=4, max_distance=0.55, exclude_session=first,
    )
    assert session.models.chat.generate.call_args.args[0][-1]["content"] == "previous exchange\nhello"
    assert session.history[0]["content"] == "hello"
    store.store_turn.assert_called_once_with("hello", "answer", session_id=first)
    session.reset()
    assert session.session_id != first and not session.history


def test_storage_failures_leave_reply_usable(monkeypatch, caplog):
    store = Mock()
    store.retrieve_relevant.side_effect = RuntimeError("secret")
    store.store_turn.side_effect = RuntimeError("secret")
    monkeypatch.setattr(chat, "open_memory", lambda: store)
    session = make_session(memory_enabled=True)
    assert session.respond("hello").result == "answer"
    assert len(session.history) == 2
    assert "secret" not in caplog.text


def test_failed_generations_never_commit(monkeypatch):
    store = Mock()
    store.retrieve_relevant.return_value = []
    monkeypatch.setattr(chat, "open_memory", lambda: store)
    session = make_session(memory_enabled=True)
    session.models.chat.generate.side_effect = ["", ModelError("failed")]
    for text in ("hello", "again", "   "):
        assert session.respond(text).status == "error"
    store.store_turn.assert_not_called()
    assert not session.history


def test_budget_preserves_persona_and_complete_recent_pairs(tmp_path):
    persona = tmp_path / "persona"
    persona.write_text("system")
    session = make_session(context_tokens=512, max_new_tokens=64)
    session = chat.ChatSession(session.models, persona)
    for i in range(50):
        text = f"turn {i}"
        assert session.respond(text, recalled="x" * 1000).status == "success"
        messages = session.models.chat.generate.call_args.args[0]
        assert sum(map(cost, messages)) + 64 + 128 <= 512
        assert messages[0] == {"role": "system", "content": "system"}
        assert messages[-1]["content"] == text
        assert [m["role"] for m in messages[1:-1]] == ["user", "assistant"] * ((len(messages)-2)//2)
        assert sum(map(cost, session.history)) <= 512
    assert messages[-3]["content"] == "turn 48"
    assert "turn 0" not in str(messages)


def test_oversized_multibyte_message_leaves_history_intact():
    session = make_session(context_tokens=512, max_new_tokens=64)
    session.respond("first")
    before = session.history.copy()
    assert session.respond("🌱" * 100).status == "error"
    assert session.history == before
    assert session.models.chat.generate.call_count == 1


def test_invalid_reply_reservation():
    with pytest.raises(ValidationError):
        Settings(context_tokens=1024, max_new_tokens=1024)


def test_restart_with_real_chroma_and_stub_models(tmp_path):
    pytest.importorskip("chromadb")
    code = """
import sys
from unittest.mock import Mock
from agents.chat import memory
from nova import chat
from nova.models import ModelManager
from nova.settings import Settings

memory.embed = lambda text: [0.0, 1.0] if text == "unrelated" else [1.0, 0.0]
store = memory.ConversationalMemory(sys.argv[1])
chat.open_memory = lambda: store
models = ModelManager(Settings(memory_enabled=True))
models.chat = Mock()
models.chat.generate.return_value = "noted"
session = chat.ChatSession(models, persona=None)
if sys.argv[2] == "write":
    assert session.respond("favorite tea is jasmine").status == "success"
    assert store.count() == 1
    assert not session._recall("tea")
else:
    assert not session._recall("unrelated")
    assert session.respond("which tea?").status == "success"
    assert "jasmine" in models.chat.generate.call_args.args[0][-1]["content"]
    assert store.count() == 2
    assert set(store._collection.get()["documents"]) == {
        "User: favorite tea is jasmine\\nNova: noted", "User: which tea?\\nNova: noted",
    }
"""
    for phase in ("write", "read"):
        subprocess.run([sys.executable, "-c", code, str(tmp_path), phase], check=True, timeout=60)
