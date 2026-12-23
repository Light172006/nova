"""Tests for Nova's web agent Pydantic v2 schemas, grounding, and retry logic."""

from __future__ import annotations

import json
from typing import Any

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from pydantic import ValidationError

from agents.web.agent import parse_web_response, run_web_agent
from agents.web.schemas import (
    Source,
    WebAgentResponse,
    WebResult,
    extract_json_object,
    ground_sources,
)


def _valid_payload(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "status": "success",
        "result": {
            "summary": "Python 3.13 introduced free-threaded mode and an improved interactive interpreter.",
            "key_points": ["Free-threaded CPython build is experimental.", "JIT compiler added."],
            "sources": [
                {
                    "title": "Python 3.13 Release Notes",
                    "url": "https://docs.python.org/3.13/whatsnew/3.13.html",
                    "published": "2024-10-07",
                }
            ],
            "caveats": "",
        },
        "needs_followup": False,
    }
    base.update(overrides)
    return base


def test_valid_full_response_parses_correctly() -> None:
    raw = json.dumps(_valid_payload())
    parsed = parse_web_response(raw)

    assert parsed.status == "success"
    assert parsed.needs_followup is False
    assert len(parsed.result.sources) == 1
    assert parsed.result.sources[0].published == "2024-10-07"


def test_extracts_json_from_fences_and_surrounding_prose() -> None:
    payload = json.dumps(_valid_payload())
    raw = f"Here are the findings:\n```json\n{payload}\n```\nLet me know if you need more."

    parsed = parse_web_response(raw)
    assert parsed.status == "success"
    assert parsed.result.sources[0].title == "Python 3.13 Release Notes"


def test_extracts_json_with_braces_inside_string_values() -> None:
    payload = _valid_payload()
    payload["result"]["summary"] = 'Use {"a": 1} and {x} carefully inside JSON strings.'
    raw = f"Prefix prose {json.dumps(payload)} trailing prose"

    extracted = extract_json_object(raw)
    parsed = WebAgentResponse.model_validate_json(extracted)
    assert '{"a": 1}' in parsed.result.summary


@pytest.mark.parametrize("bad_text", ["", "no json here", "{unclosed: true", "just [1, 2, 3]"])
def test_no_json_raises_value_error(bad_text: str) -> None:
    with pytest.raises(ValueError):
        extract_json_object(bad_text)


def test_invalid_or_missing_status_and_non_http_url_raise_validation_error() -> None:
    bad_status = _valid_payload(status="done")
    with pytest.raises(ValidationError):
        WebAgentResponse.model_validate(bad_status)

    missing_status = _valid_payload()
    del missing_status["status"]
    with pytest.raises(ValidationError):
        WebAgentResponse.model_validate(missing_status)

    bad_url = _valid_payload()
    bad_url["result"]["sources"][0]["url"] = "ftp://example.com/file"
    with pytest.raises(ValidationError):
        WebAgentResponse.model_validate(bad_url)


def test_status_contract_rules() -> None:
    no_sources = _valid_payload()
    no_sources["result"]["sources"] = []
    with pytest.raises(ValidationError):
        WebAgentResponse.model_validate(no_sources)

    empty_summary = _valid_payload()
    empty_summary["result"]["summary"] = "   "
    with pytest.raises(ValidationError):
        WebAgentResponse.model_validate(empty_summary)

    partial = _valid_payload(status="partial")
    partial["result"]["sources"] = []
    parsed = WebAgentResponse.model_validate(partial)
    assert parsed.status == "partial"
    assert parsed.result.sources == []


def test_extra_unknown_keys_are_ignored() -> None:
    payload = _valid_payload(unexpected_top="drop me")
    payload["result"]["extra_field"] = 123
    payload["result"]["sources"][0]["score"] = 0.99

    parsed = WebAgentResponse.model_validate(payload)
    dumped = parsed.model_dump(mode="json")
    assert set(dumped.keys()) == {"status", "result", "needs_followup"}
    assert "extra_field" not in dumped["result"]
    assert "score" not in dumped["result"]["sources"][0]


def test_soft_truncation_and_list_caps() -> None:
    payload = {
        "status": "success",
        "result": {
            "summary": ("summaryword " * 150).strip(),
            "key_points": ["", "   ", *[("kpword " * 60).strip() for _ in range(10)]],
            "sources": [
                {"title": "T", "url": f"https://example.com/{i}", "published": "unknown"}
                for i in range(7)
            ],
            "caveats": "c" * 650,
        },
        "needs_followup": False,
    }

    parsed = WebAgentResponse.model_validate(payload)
    assert len(parsed.result.summary) <= 1200
    assert parsed.result.summary.endswith("...")
    assert len(parsed.result.key_points) == 8
    assert all(len(kp) <= 300 for kp in parsed.result.key_points)
    assert len(parsed.result.sources) == 5
    assert len(parsed.result.caveats) <= 500


def test_duplicate_source_urls_are_deduped() -> None:
    payload = _valid_payload()
    payload["result"]["sources"] = [
        {"title": "First", "url": "https://example.com/article/", "published": "unknown"},
        {"title": "Duplicate", "url": "https://example.com/article#top", "published": "unknown"},
        {"title": "Second", "url": "https://example.com/other", "published": "unknown"},
    ]

    parsed = WebAgentResponse.model_validate(payload)
    assert [s.title for s in parsed.result.sources] == ["First", "Second"]


def test_published_date_normalization() -> None:
    s1 = Source(title="ISO", url="https://example.com/1", published="2026-12-01T14:30:00Z")
    s2 = Source(title="Garbage", url="https://example.com/2", published="recently-ish")
    s3 = Source(title="BadDate", url="https://example.com/3", published="2026-02-30")

    assert s1.published == "2026-12-01"
    assert s2.published == "unknown"
    assert s3.published == "unknown"


def test_title_whitespace_collapsed_and_empty_falls_back_to_hostname() -> None:
    s1 = Source(title="Line\n  One\t\tTwo", url="https://example.com/1")
    s2 = Source(title="   \n ", url="https://docs.python.org/3/")

    assert s1.title == "Line One Two"
    assert s2.title == "docs.python.org"


def test_failure_classmethod_validates() -> None:
    resp = WebAgentResponse.failure("Timed out reaching provider.")
    assert resp.status == "error"
    assert resp.needs_followup is True
    assert resp.result.summary == "Timed out reaching provider."


def test_ground_sources_filters_unseen_and_downgrades_success_to_partial() -> None:
    resp = WebAgentResponse.model_validate(_valid_payload())
    grounded = ground_sources(resp, seen_urls=["https://other.example.com/page"])

    assert grounded.status == "partial"
    assert grounded.result.sources == []
    assert "Some cited sources could not be verified and were removed." in grounded.result.caveats


def test_model_dump_json_mode_round_trip() -> None:
    parsed = WebAgentResponse.model_validate(_valid_payload())
    dumped = parsed.model_dump(mode="json")

    assert set(dumped.keys()) == {"status", "result", "needs_followup"}
    assert set(dumped["result"].keys()) == {"summary", "key_points", "sources", "caveats"}
    assert WebAgentResponse.model_validate(dumped) == parsed


def test_retry_recovers_on_second_attempt_and_grounds_sources() -> None:
    class _FakeAgent:
        def __init__(self) -> None:
            self.calls = 0

        def invoke(self, _payload: dict[str, Any]) -> dict[str, Any]:
            self.calls += 1
            return {
                "messages": [
                    ToolMessage(
                        content="1. Real | https://docs.python.org/3.13/whatsnew/3.13.html/ | published: 2024-10-07",
                        name="web_search",
                        tool_call_id="t1",
                    ),
                    AIMessage(content="not valid json at all"),
                ]
            }

    repair_calls: list[list[Any]] = []

    def _repair_llm(messages: list[Any]) -> AIMessage:
        repair_calls.append(messages)
        return AIMessage(content=json.dumps(_valid_payload()))

    fake_agent = _FakeAgent()
    resp = run_web_agent("python 3.13", agent=fake_agent, repair_llm=_repair_llm)

    assert fake_agent.calls == 1
    assert len(repair_calls) == 1
    assert resp.status == "success"
    assert len(resp.result.sources) == 1


def test_two_bad_outputs_return_failure_without_raising() -> None:
    class _FakeAgent:
        def invoke(self, _payload: dict[str, Any]) -> dict[str, Any]:
            return {"messages": [AIMessage(content="still not json")]}

    repair_calls = 0

    def _bad_repair(_messages: list[Any]) -> AIMessage:
        nonlocal repair_calls
        repair_calls += 1
        return AIMessage(content='{"status": "success", "result": {"summary": "no sources"}, "needs_followup": false}')

    resp = run_web_agent("test query", agent=_FakeAgent(), repair_llm=_bad_repair)

    assert repair_calls == 1
    assert resp.status == "error"
    assert resp.needs_followup is True
    assert resp.result.summary == "Could not produce a valid structured answer."


def test_repair_provider_error_returns_failure_without_raising() -> None:
    class _FakeAgent:
        def invoke(self, _payload: dict[str, Any]) -> dict[str, Any]:
            return {"messages": [AIMessage(content="bad json")]}

    def _failing_repair(_messages: list[Any]) -> AIMessage:
        raise RuntimeError("provider unavailable")

    resp = run_web_agent("test query", agent=_FakeAgent(), repair_llm=_failing_repair)

    assert resp.status == "error"
    assert resp.needs_followup is True
    assert resp.result.summary == "Could not produce a valid structured answer."


def test_default_web_entry_point_respects_disabled_config(monkeypatch):
    from nova.settings import Settings

    monkeypatch.setattr("agents.web.agent.load_settings", Settings)
    response = run_web_agent("private")
    assert response.status == "error"
    assert "allow_web" in response.result.summary


def test_injected_agent_never_sends_repair_to_default_provider(monkeypatch):
    class Fake:
        def invoke(self, payload):
            return {"messages": [AIMessage(content="bad output")]}

    monkeypatch.setattr("agents.web.agent.load_settings", lambda: pytest.fail("unexpected provider"))
    assert run_web_agent("private", agent=Fake()).status == "error"
