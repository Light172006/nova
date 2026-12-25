import json

import httpx
import pytest

from evaluation import __main__ as evaluation


@pytest.mark.parametrize("mode", ["installed", "missing", "hosted", "offline"])
def test_routing_pilot_through_local_http(tmp_path, monkeypatch, capsys, mode):
    calls = []

    def respond(request):
        assert request.url.host == "127.0.0.1"
        assert request.url.port == 11434
        calls.append(request.url.path)
        if mode == "offline":
            raise httpx.ConnectError("unavailable", request=request)
        if request.url.path == "/api/version":
            return httpx.Response(200, json={"version": "test-double"})
        if request.url.path == "/api/tags":
            models = [{
                "model": "gemma2:2b", "digest": "test-digest",
                "details": {"quantization_level": "test-quantization"},
            }]
            return httpx.Response(200, json={"models": [] if mode == "missing" else models})
        payload = json.loads(request.content)
        assert payload["model"] == "gemma2:2b"
        if request.url.path == "/api/show":
            remote = {"remote_model": "hosted"} if mode == "hosted" else {}
            return httpx.Response(200, json={"details": {"family": "gemma2"}, **remote})
        assert request.url.path == "/api/chat" and mode == "installed"
        assert payload["format"]["enum"] == [0, 1]
        assert payload["options"]["num_predict"] == 8 and "think" not in payload
        text = payload["messages"][-1]["content"]
        content = "1" if text == "Can you explain how photosynthesis works?" else "0"
        return httpx.Response(200, json={"message": {"content": content}})

    client_type = httpx.Client
    transport = httpx.MockTransport(respond)

    def client(**kwargs):
        assert kwargs["trust_env"] is False and kwargs["follow_redirects"] is False
        return client_type(transport=transport, **kwargs)

    def post(url, *, json, **kwargs):
        with client(**kwargs) as session:
            return session.post(url, json=json)

    monkeypatch.setattr(httpx, "Client", client)
    monkeypatch.setattr(httpx, "post", post)
    monkeypatch.setattr(evaluation, "RESULTS", tmp_path / "results")
    evaluation.main(["--models", "gemma2:2b", "--suite", "routing", "--runs", "2"])

    output, = evaluation.RESULTS.iterdir()
    rows = [json.loads(line) for line in (output / "results.jsonl").read_text(encoding="utf-8").splitlines()]
    routes = [row for row in rows if row["kind"] == "routing"]
    classified = [row for row in rows if row["kind"] == "classifier"]
    deferred = sum(row["route_action"] == "classify" for row in routes)
    assert len(routes) >= 40 and len(classified) == deferred * 2
    assert {row["run"] for row in classified} == {1, 2}
    assert rows[0]["kind"] == "run"
    report = (output / "summary.md").read_text(encoding="utf-8")
    assert "Deterministic router" in report and "Classifier — gemma2:2b" in report
    if mode == "installed":
        assert calls.count("/api/chat") == deferred * 2
        assert {row["status"] for row in classified} == {"measured"}
        assert "External question routed to chat — 2" in report
        assert any(row["expected"] == "chat" and row["outcome"] == "preview" for row in classified)
        model, = [row for row in rows if row["kind"] == "model"]
        assert model["digest"] == "test-digest"
        assert model["quantization"] == "test-quantization"
    else:
        assert "/api/chat" not in calls
        assert {row["status"] for row in classified} == {"not run"}
        assert "not run" in capsys.readouterr().out
