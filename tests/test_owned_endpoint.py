import json
import os
import socket
import subprocess
import sys
from contextlib import closing

import httpx
import pytest

from evaluation import performance
from nova import ollama
from nova.ollama import LocalChat
from nova.settings import Settings


def test_owned_scope_routes_all_local_requests_and_restores_cli_default(monkeypatch):
    paths = []
    verified = []

    def resolve():
        verified.append(True)
        return "http://127.0.0.1:55001"

    def request(req):
        assert req.url.port == 55001
        paths.append(req.url.path)
        body = json.loads(req.content) if req.content else {}
        if req.url.path.endswith("/show"):
            return httpx.Response(200, json={"details": {"family": "gemma"}})
        if req.url.path.endswith("/embed"):
            return httpx.Response(200, json={"embeddings": [[0.5]]})
        if req.url.path.endswith("/ps"):
            return httpx.Response(200, json={"models": []})
        if body.get("stream"):
            return httpx.Response(200, text='{"message":{"content":"hello"},"done":true}\n')
        return httpx.Response(200, json={"message": {"content": "1"}})

    client = httpx.Client(transport=httpx.MockTransport(request))
    monkeypatch.setattr(ollama, "_new_local_client",
                        lambda: httpx.Client(transport=httpx.MockTransport(request)))
    monkeypatch.setattr(performance.httpx, "get", lambda url, **kw: client.get(url))
    token = ollama._owned_endpoint.set(resolve)
    try:
        chat = LocalChat(Settings())
        assert chat.generate([{"role": "user", "content": "hi"}]) == "hello"
        assert chat.is_conversational("hi")
        assert ollama.embed("hi") == [0.5]
        assert performance._running("gemma2:2b") is None
        assert paths == ["/api/show", "/api/chat", "/api/show", "/api/chat",
                         "/api/show", "/api/embed", "/api/ps"]
        assert len(verified) == len(paths)
    finally:
        ollama._owned_endpoint.reset(token)
        client.close()
    assert ollama.endpoint_url() == "http://127.0.0.1:11434"


def test_owned_listener_refusal_precedes_http_dispatch(monkeypatch):
    def refuse():
        raise ollama.ModelError("Listener belongs to another process.")

    def unexpected(*args, **kwargs):
        pytest.fail("Request sent despite listener refusal")

    monkeypatch.setattr(ollama.httpx, "post", unexpected)
    token = ollama._owned_endpoint.set(refuse)
    try:
        with pytest.raises(ollama.ModelError, match="another process"):
            ollama.embed("hi")
        with pytest.raises(ollama.ModelError, match="another process"):
            with closing(LocalChat(Settings()).stream_generation([])) as stream:
                next(stream)
    finally:
        ollama._owned_endpoint.reset(token)


@pytest.mark.skipif(os.name != "nt", reason="Windows TCP ownership")
def test_colliding_loopback_listener_is_rejected():
    from nova.owned_worker import OwnedListener

    with socket.socket() as occupied:
        occupied.bind(("127.0.0.1", 0))
        occupied.listen()
        port = occupied.getsockname()[1]
        with subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"]) as other:
            try:
                listener = OwnedListener(other.pid, port)
                try:
                    with pytest.raises(ollama.ModelError, match="owned Ollama loopback"):
                        listener()
                finally:
                    listener.close()
            finally:
                other.terminate()


def test_failed_warmup_never_reports_ready(monkeypatch, tmp_path):
    from nova import owned_worker

    def mock(req):
        if req.url.path == "/api/version":
            return httpx.Response(200, json={"version": "fixture"})
        if req.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [
                {"name": "gemma2:2b", "digest": "a" * 64},
            ]})
        assert req.url.path == "/api/generate"
        return httpx.Response(500)

    monkeypatch.setattr(owned_worker, "load_settings", Settings)
    monkeypatch.setattr(owned_worker, "_check_local", lambda model: {})
    status = tmp_path / "ready.json"
    with httpx.Client(transport=httpx.MockTransport(mock)) as client:
        with pytest.raises(httpx.HTTPStatusError):
            owned_worker.worker(client, lambda: "http://127.0.0.1:55001", status, False)
    assert not status.exists()


def test_snapshot_rejects_same_store_via_alias(tmp_path):
    from nova.owned_worker import snapshot

    store = tmp_path / "models"
    store.mkdir()
    with pytest.raises(ollama.ModelError, match="must be separate"):
        snapshot(store, store / ".." / "models")
    assert list(store.iterdir()) == []


def test_unload_retries_busy_runner_without_skipping_other_model():
    from nova.owned_worker import unload

    remaining = ["gemma2:2b", "all-minilm:latest"]
    requests = []

    def mock(req):
        if req.url.path == "/api/ps":
            return httpx.Response(200, json={"models": [{"name": name} for name in remaining]})
        model = json.loads(req.content)["model"]
        requests.append(model)
        if len(requests) == 1:
            return httpx.Response(503)
        remaining.remove(model)
        return httpx.Response(200, json={"done": True})

    with httpx.Client(transport=httpx.MockTransport(mock)) as client:
        unload(client, lambda: "http://127.0.0.1:55001")
    assert requests == ["gemma2:2b", "all-minilm:latest", "gemma2:2b"]
    assert remaining == []
