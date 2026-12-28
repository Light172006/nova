from contextlib import contextmanager
from types import SimpleNamespace

import httpx
import pytest

from nova import ollama
from nova.chat import ChatSession
from nova.models import ModelManager
from nova.settings import Settings, load_settings


pytestmark = pytest.mark.usefixtures("mock_ollama_client")


def mock_ollama(monkeypatch, *responses):
    requests = []
    replies = iter(responses)

    def post(url, **kwargs):
        assert kwargs["trust_env"] is False
        assert kwargs["follow_redirects"] is False
        requests.append((url, kwargs["json"]))
        response = next(replies)
        if isinstance(response, Exception):
            raise response
        return response

    @contextmanager
    def stream(method, url, **kwargs):
        assert method == "POST"
        yield post(url, **kwargs)

    monkeypatch.setattr(httpx, "post", post)
    monkeypatch.setattr(httpx, "stream", stream)
    return requests


LOCAL = httpx.Response(200, json={"details": {"family": "gemma2"}})


def test_upgrade_existing_config(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text("local_model: google/gemma-2-2b-it\nallow_downloads: true\nmax_new_tokens: 33")
    assert load_settings(config) == Settings(local_model="gemma2:2b", max_new_tokens=33)


def test_chat_request(monkeypatch):
    calls = mock_ollama(monkeypatch, LOCAL, httpx.Response(200, text='{"message":{"content":" Hi "}}\n{"done":true}\n'))
    session = ChatSession(ModelManager(Settings(local_model="llama3.2:3b", max_new_tokens=45)))
    assert session.respond("hello").result == "Hi"
    assert calls[0][1] == {"model": "llama3.2:3b"}
    url, body = calls[1]
    assert url == "http://127.0.0.1:11434/api/chat"
    assert body["model"] == "llama3.2:3b"
    assert body["messages"][0]["role"] == "system"
    assert body["messages"][1] == {"role": "user", "content": "hello"}
    assert body["stream"] is True and "think" not in body
    assert body["options"]["num_predict"] == 45
    assert body["options"]["num_ctx"] == 8192


@pytest.mark.parametrize("failure, advice", [
    (httpx.ConnectError("secret"), "ollama serve"),
    (httpx.ReadTimeout("secret"), "timed out"),
    (httpx.Response(404), "ollama pull gemma2:2b"),
    (httpx.Response(500, text="secret"), "HTTP 500"),
    (httpx.Response(200, text="secret"), "invalid JSON"),
    (httpx.Response(200, json={"remote_host": "https://example.com"}), "Hosted models"),
])
def test_failure_before_sending_prompt(monkeypatch, failure, advice):
    calls = mock_ollama(monkeypatch, failure)
    session = ChatSession(ModelManager(Settings()))
    reply = session.respond("secret")
    assert reply.status == "error" and advice in reply.result
    assert "secret" not in str(calls) + reply.result
    assert len(session.history) == 1


def test_missing_message(monkeypatch):
    mock_ollama(monkeypatch, LOCAL, httpx.Response(200, json={}))
    assert ChatSession(ModelManager(Settings())).respond("hello").status == "error"


def test_embedding_uses_local_minilm(monkeypatch):
    calls = mock_ollama(monkeypatch, LOCAL, httpx.Response(200, json={"embeddings": [[0.5]]}))
    assert ollama.embed("hello") == [0.5]
    assert calls[1] == ("http://127.0.0.1:11434/api/embed", {"model": "all-minilm", "input": "hello"})


@pytest.mark.parametrize("output,expected", [(" 2 ", 2), ("0", 0), ("3", 0), ("a guessed fact", 0)])
def test_source_selection_is_constrained(monkeypatch, output, expected):
    calls = mock_ollama(monkeypatch, LOCAL, httpx.Response(200, json={"message": {"content": output}}))
    assert ModelManager(Settings()).chat.select_source("records", 2) == expected
    assert calls[1][1]["format"] == {"type": "integer", "enum": [0, 1, 2]}
    assert calls[1][1]["options"]["temperature"] == 0


@pytest.mark.parametrize("label,expected", [("1", True), ("0", False), ("chat", False), ("", False)])
def test_local_intent_classifier(monkeypatch, label, expected):
    calls = mock_ollama(monkeypatch, LOCAL, httpx.Response(200, json={"message": {"content": label}}))
    assert ollama.LocalChat(Settings()).is_conversational("some input") is expected
    body = calls[1][1]
    assert body["messages"][-1] == {"role": "user", "content": "some input"}
    assert body["format"]["enum"] == [0, 1]


def test_coding_response_preserves_whitespace(monkeypatch):
    response = httpx.Response(200, json={"message": {"content": '{"replacement":"  line\\n"}'}})
    calls = mock_ollama(monkeypatch, LOCAL, response)
    model = ollama.LocalChat(Settings())
    messages = [{"role": "user", "content": "selected range"}]
    assert model.propose_code(messages) == "  line\n"
    assert calls[1][1]["format"]["required"] == ["replacement"]
    assert calls[1][1]["messages"] == messages


@pytest.mark.parametrize("reason,content", [("length", '{"replacement":"line"}'), ("stop", "oops")])
def test_invalid_or_truncated_coding_response(monkeypatch, reason, content):
    response = httpx.Response(200, json={"done_reason": reason, "message": {"content": content}})
    mock_ollama(monkeypatch, LOCAL, response)
    with pytest.raises(ollama.ModelError):
        ollama.LocalChat(Settings()).propose_code([])


@pytest.mark.parametrize("context,configured,budget,setting", [
    (8192, 1024, 1024, "coding_max_new_tokens"),
    (512, 1024, 256, "context_tokens"),
    (8192, 1500, 1500, "coding_max_new_tokens"),
])
def test_coding_budget_reserves_context_and_reports_limiting_setting(
    monkeypatch, context, configured, budget, setting,
):
    response = httpx.Response(200, json={"done_reason": "length"})
    calls = mock_ollama(monkeypatch, LOCAL, response)
    model = ollama.LocalChat(Settings(context_tokens=context, coding_max_new_tokens=configured))
    with pytest.raises(ollama.ModelError, match=rf"{budget} tokens.*raise {setting}"):
        model.propose_code([])
    assert calls[1][1]["options"]["num_predict"] == budget


def test_thinking_model_uses_direct_answer_in_chat_and_selectors(monkeypatch):
    info = httpx.Response(200, json={"details": {"family": "qwen3"}, "capabilities": ["completion", "thinking"]})
    label = httpx.Response(200, json={"message": {"content": "1"}})
    response = httpx.Response(200, text='{"message":{"content":"OK"}}\n{"done":true}\n')
    calls = mock_ollama(monkeypatch, info, label, info, label, info, response)
    chat = ollama.LocalChat(Settings(local_model="qwen3:1.7b"))
    assert chat.is_conversational("hello")
    assert chat.select_source("records", 2) == 1
    assert chat.generate([]) == "OK"
    assert all(payload["think"] is False for url, payload in calls if url.endswith("/chat"))


def test_interrupted_stream_closes_without_returning_a_partial_reply(monkeypatch):
    # Inject Ctrl+C on the synchronous path. The worker wait has its own tests.
    monkeypatch.setattr(ollama, "os", SimpleNamespace(name="posix"))
    mock_ollama(monkeypatch, LOCAL)
    cleaned_up = []

    class Stream:
        is_success = True

        def iter_lines(self):
            yield '{"message":{"content":"partial"}}'
            raise KeyboardInterrupt

    @contextmanager
    def interrupted(*_args, **_kwargs):
        try:
            yield Stream()
        finally:
            cleaned_up.append(True)

    monkeypatch.setattr(httpx, "stream", interrupted)
    session = ChatSession(ModelManager(Settings()))
    original = session.history.copy()
    with pytest.raises(KeyboardInterrupt):
        session.respond("hello")
    assert cleaned_up == [True]
    assert session.history == original


def test_budget_learns_from_completed_prompts_but_stays_safe_on_dense_input(monkeypatch):
    def stream(count):
        return httpx.Response(200, text=(
            '{"message":{"content":"ok"}}\n' + '{"done":true,"prompt_eval_count":%d}\n' % count
        ))

    calls = mock_ollama(monkeypatch, LOCAL, stream(100), LOCAL, stream(200))
    session = ChatSession(ModelManager(Settings(context_tokens=1024, max_new_tokens=128)), persona=None)
    assert session.respond("A short sentence for the calibration sample. " * 8).status == "success"
    # Repeated prose exceeds the old byte budget but fits the measured density.
    assert session.respond("A short sentence for the calibration sample. " * 20).status == "success"
    for dense in ("1234567890" * 90, "🌅" * 225):
        assert session.respond(dense).status == "error"
    assert len(calls) == 4
