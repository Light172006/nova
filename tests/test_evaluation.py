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


def test_recall_data_keeps_expected_sources_after_ranking():
    from evaluation.quality import load_cases, recall_case

    cases = load_cases("recall")
    assert len(cases) >= 15
    for case in cases:
        seen = []

        class Chat:
            def select_source(self, prompt, count):
                seen.append(count)
                if case["expected_source"]:
                    expected = case["sources"][case["expected_source"] - 1]
                    return next(json.loads(line)["source"] for line in prompt.splitlines()[2:]
                                if json.loads(line)["quote"] == expected)
                return 0

        assert recall_case(Chat(), case, None)["outcome"] == "correct"
        assert len(seen) == 1


def test_coding_suite_applies_exact_fixture_edits(tmp_path):
    from unittest.mock import Mock

    from evaluation.quality import coding_case, load_cases

    cases = load_cases("coding")
    assert {row["file"].split(".")[-1] for row in cases} == {"py", "c", "cpp"}
    assert len(cases) >= 10
    for case in cases:
        chat = Mock()
        chat.propose_code.return_value = case["expected"].splitlines(keepends=True)[case["line"] - 1]
        assert coding_case(chat, case, tmp_path)["outcome"] == "correct"
        assert not list(tmp_path.iterdir())


def test_persona_sheet_blinds_models_and_uses_all_turns(tmp_path):
    from unittest.mock import Mock

    from evaluation.quality import blind_sheet, load_cases, persona_case
    from nova.settings import Settings

    data = load_cases("persona")
    assert len(data) == 3 and all(len(case["turns"]) == 30 for case in data)
    rows = []
    for tag in ("gemma2:2b", "qwen3:1.7b"):
        chat = Mock(settings=Settings(local_model=tag))
        chat.generate.return_value = f"I am {tag}."
        case = data[0]
        rows.append({"model": tag, "id": case["id"], "run": 1, "status": "measured",
                     **persona_case(chat, case, tmp_path)})
        assert chat.generate.call_count == 30
    assert blind_sheet(rows, tmp_path)
    sheet = (tmp_path / "persona-blind.csv").read_text(encoding="utf-8-sig")
    assert "Answer 1,Answer 2" in sheet
    assert "gemma" not in sheet and "qwen" not in sheet
    key, = json.loads((tmp_path / "persona-key.json").read_text(encoding="utf-8"))
    assert set(key["answer_order"]) == {"gemma2:2b", "qwen3:1.7b"}


def test_performance_collects_stream_duration_and_counts():
    from types import SimpleNamespace

    from evaluation.performance import _generate

    chat = SimpleNamespace(stream_generation=lambda _messages: (
        chunk for chunk in (
            {"message": {"thinking": "not a visible token"}},
            {"message": {"content": "a"}},
            {"done": True, "eval_count": 20, "eval_duration": 500_000_000, "load_duration": 123},
        )
    ))
    result = _generate(chat, "Synthetic prompt")
    assert 0 <= result["first_token_s"] <= result["wall_s"]
    assert result["tokens_per_s"] == 40
    assert result["ollama"]["load_duration"] == 123


def test_warm_ranking_reuses_statement_terms(monkeypatch):
    from unittest.mock import Mock
    from nova import recall

    notes = [recall.Statement(f"I packed notebook {i}", "test", str(i), str(i)) for i in range(50)]
    expected = recall.rank_statements("Which notebook did I pack?", notes, {}, None, 4)
    tokenize = Mock(wraps=recall._terms)
    monkeypatch.setattr(recall, "_terms", tokenize)
    assert recall.rank_statements("Which notebook did I pack?", notes, {}, None, 4) == expected
    assert tokenize.call_count <= 1
