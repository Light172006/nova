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


@pytest.mark.parametrize("density", [1, 2, 4, 8])
def test_near_context_converges_even_if_server_clips_large_probes(monkeypatch, density):
    from evaluation import performance
    from nova.ollama import LocalChat
    from nova.settings import Settings

    chat = LocalChat(Settings())

    def clipped(_chat, prompt, *, calibration=False):
        tokens = min(8192, density * len(prompt.split()) + 10)
        return {"ollama": {"prompt_eval_count": tokens}}

    monkeypatch.setattr(performance, "_generate", clipped)
    count = performance._near_prompt(chat, "Reply")
    tokens = clipped(chat, performance._large_text(count, "Reply", 1))["ollama"]["prompt_eval_count"]
    assert 0.80 * 8192 <= tokens <= 8192 - 200


def test_restart_suite_uses_isolated_persistence(tmp_path, monkeypatch):
    import subprocess
    import sys
    from evaluation import restart
    from evaluation.quality import load_cases
    from nova.ollama import LocalChat
    from nova.settings import Settings

    case = load_cases("restart")[0]
    chat = LocalChat(Settings())
    monkeypatch.setattr("agents.chat.memory.embed", lambda text: [0.2, 0.3])
    monkeypatch.setattr(LocalChat, "generate", lambda *_: pytest.fail("lost recall evidence"))
    monkeypatch.setattr(LocalChat, "select_source", lambda self, text, count: 1)
    monkeypatch.setattr(LocalChat, "is_conversational", lambda *_: pytest.fail("routed to classifier"))
    run = subprocess.run

    def isolated_worker(args, **kwargs):
        if args[1:3] != ["-m", "evaluation.restart"]:
            return run(args, **kwargs)
        # Execute the real seed entry point in a second interpreter with offline models.
        script = """
import runpy
import agents.chat.memory as memory
from nova.ollama import LocalChat
memory.embed = lambda _: [0.2, 0.3]
LocalChat.generate = lambda *_: "Stored."
runpy.run_module("evaluation.restart", run_name="__main__")
"""
        return run([sys.executable, "-c", script, *args[3:]], **kwargs)

    monkeypatch.setattr(restart.subprocess, "run", isolated_worker)
    result = restart.restart_case(chat, case, tmp_path)
    assert result["outcome"] == "correct"


def test_extended_edits_measure_multiline_and_rejection(tmp_path):
    from unittest.mock import Mock
    from evaluation.quality import coding_case, load_cases

    cases = load_cases("edits")
    assert any(case.get("end", 0) > case["line"] for case in cases)
    assert any("reject" in case for case in cases)
    for case in cases:
        model = Mock()
        if "reject" not in case:
            model.propose_code.return_value = case["replacement"]
        assert coding_case(model, case, tmp_path)["outcome"] == "correct"
        if "reject" in case:
            model.propose_code.assert_not_called()


def test_turn_timing_measures_the_pipeline(monkeypatch):
    from unittest.mock import Mock
    from evaluation import voice
    from nova.orchestrator import reply

    clock = iter([1.0, 2.0, 4.0, 9.0])
    monkeypatch.setattr(voice, "perf_counter", lambda: next(clock))
    monkeypatch.setattr(voice, "_transcribe", lambda *_: {"transcript": "heard"})
    app = Mock()
    app.respond.return_value = reply("Answer")
    tts = Mock()
    tts.audio_chunks.return_value = (chunk for chunk in [b"", b"x"])
    case = {"text": "hello", "wav": "synthetic.wav"}
    assert voice.timed_turn(app, case)["wall_s"] == 1.0
    app.respond.assert_called_once_with("hello")
    assert voice.timed_turn(app, case, Mock(), tts)["wall_s"] == 5.0
    app.respond.assert_called_with("heard")
    tts.audio_chunks.assert_called_once_with("Answer")


def test_calibration_uses_token_counts_even_when_first_token_is_invisible(monkeypatch):
    from evaluation import performance
    from nova.ollama import LocalChat, ModelError
    from nova.settings import Settings

    def silent_stream(self, messages):
        yield {"done": True, "prompt_eval_count": 7040}

    monkeypatch.setattr(LocalChat, "stream_generation", silent_stream)
    chat = LocalChat(Settings())
    assert performance._near_prompt(chat, "Reply") > 0
    with pytest.raises(ModelError, match="visible token"):
        performance._generate(chat, "Reply")
