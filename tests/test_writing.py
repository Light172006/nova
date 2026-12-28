from unittest.mock import Mock

import pytest

from agents.web import agent
from agents.web.schemas import WebAgentResponse
from nova.chat import ChatSession
from nova.models import ModelError, ModelManager
from nova.orchestrator import Orchestrator
from nova.settings import Settings


@pytest.fixture
def workflow(monkeypatch):
    models = ModelManager(Settings(allow_web=True, allow_cloud=True))
    models.chat = Mock()
    models.chat.generate.return_value = "The timetable is provisional [1]."
    research = Mock(return_value=WebAgentResponse.model_validate({
        "status": "partial",
        "needs_followup": False,
        "result": {
            "summary": "The transit agency posted a provisional timetable.",
            "sources": [{"title": "Transit agency notice", "url": "https://example.org/transit"}],
            "caveats": "Final times are pending.",
        },
    }))
    monkeypatch.setattr(agent, "run_web_agent", research)
    return Orchestrator(ChatSession(models)), research


def test_draft_isolated_and_approved_exactly_once(workflow):
    app, research = workflow
    models = app.session.models
    app.respond("/chat unrelated private history")
    before = app.session.history.copy()
    models.chat.generate.reset_mock()
    app.session.memory = Mock()

    preview = app.respond("/draft new transit timetable | memo for a private team")
    assert preview.needs_followup and "new transit timetable" in preview.result
    assert "private team" not in preview.result
    research.assert_not_called()
    models.chat.generate.assert_not_called()

    draft = app.respond("/confirm")
    research.assert_called_once_with("new transit timetable", models=models)
    prompt = models.chat.generate.call_args.args[0][-1]["content"]
    assert "private team" in prompt and "provisional timetable" in prompt
    assert "unrelated private history" not in prompt
    assert app.session.history == before and not app.session.memory.mock_calls
    assert draft.status == "partial" and draft.needs_followup
    assert "[1] Transit agency notice  https://example.org/transit" in draft.result
    assert "Final times are pending." in draft.result

    approved = app.respond("/confirm")
    assert approved.result == draft.result.split("\n\n", 1)[1]
    assert approved.status == "partial" and not approved.needs_followup
    assert app.respond("/confirm").status == "error"
    assert research.call_count == models.chat.generate.call_count == 1


@pytest.mark.parametrize("interruption", ["/cancel", "/reset", "/help"])
@pytest.mark.parametrize("after_research", [False, True])
def test_draft_pending_state_expires(workflow, interruption, after_research):
    app, research = workflow
    app.respond("/draft timetable")
    if after_research:
        assert app.respond("/confirm").needs_followup
    app.respond(interruption)
    assert app.respond("/confirm").status == "error"
    assert research.call_count == int(after_research)


@pytest.mark.parametrize("text", ["/draft", "/draft | brief", "/draft topic |"])
def test_invalid_draft_usage(workflow, text):
    app, research = workflow
    assert app.respond(text).status == "error"
    research.assert_not_called()


@pytest.mark.parametrize("web,cloud", [(True, False), (False, True)])
def test_disabled_research_blocks_drafting(workflow, web, cloud):
    app, research = workflow
    app.session.models.settings = Settings(allow_web=web, allow_cloud=cloud)
    assert app.respond("/draft timetable").status == "error"
    assert app.respond("/confirm").status == "error"
    research.assert_not_called()
    app.session.models.chat.generate.assert_not_called()


@pytest.mark.parametrize("status", ["error", "partial"])
def test_failed_or_unsourced_research_stops_before_drafting(workflow, status):
    app, research = workflow
    research.return_value = WebAgentResponse.model_validate({
        "status": status, "needs_followup": True, "result": {"summary": "No usable findings."},
    })
    app.respond("/draft timetable")
    assert app.respond("/confirm").status == "error"
    assert app.respond("/confirm").status == "error"
    app.session.models.chat.generate.assert_not_called()


@pytest.mark.parametrize("error", [False, True])
def test_ollama_failure_leaves_no_draft_to_approve(workflow, error):
    app, _ = workflow
    generate = app.session.models.chat.generate
    if error:
        generate.side_effect = ModelError("Ollama unavailable.")
    else:
        generate.return_value = "  "
    app.respond("/draft timetable")
    assert app.respond("/confirm").status == "error"
    assert app.respond("/confirm").status == "error"


def test_citations_track_filtered_sources_in_research_and_draft(workflow):
    from agents.web.schemas import ground_sources
    from nova.orchestrator import render_web

    app, research = workflow
    result = WebAgentResponse.model_validate({
        "status": "success", "needs_followup": False,
        "result": {
            "summary": "Removed [1]. Kept [2]. Also kept [3].",
            "key_points": ["Second [2]. Third [4]."],
            "caveats": "See [4].",
            "sources": [
                {"title": title, "url": f"https://example.org/{slug}"}
                for title, slug in [("Gone", "a"), ("Kept", "b"), ("Copy", "b/"), ("Third", "c")]
            ],
        },
    })
    research.return_value = ground_sources(result, ["https://example.org/b", "https://example.org/c"])
    findings = render_web(research.return_value).result
    assert "Removed [1]" not in findings and "Kept [1]. Also kept [1]." in findings
    assert "Second [1]. Third [2]." in findings and "See [2]." in findings
    app.session.models.chat.generate.return_value = "From the third source [2]. Unknown [9]."
    app.respond("/draft evidence")
    preview = app.respond("/confirm")
    assert "Kept [1]" in app.session.models.chat.generate.call_args.args[0][1]["content"]
    assert "[9]" not in preview.result and "[2] Third" in preview.result
    assert "From the third source [2]" in app.respond("/confirm").result
