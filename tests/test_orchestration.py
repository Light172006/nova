import json
from unittest.mock import ANY, Mock

import pytest
from conftest import approve
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage
from langchain_core.tools import tool

from agents.web import agent
from agents.web.schemas import WebAgentResponse
from nova.authorization import Decision
from nova.automation import Windows
from nova.chat import ChatSession
from nova.contracts import AgentResponse
from nova.models import ModelManager
from nova.orchestrator import Orchestrator, route
from nova.settings import Settings


def runtime(web=True, cloud=True, review=lambda _: Decision.APPROVE):
    manager = ModelManager(Settings(allow_cloud=cloud, allow_web=web))
    manager.chat = Mock()
    manager.chat.generate.return_value = "local reply"
    return Orchestrator(ChatSession(manager), review_disclosure=review)


@pytest.mark.parametrize(
    "text,action",
    [
        ("What is the weather in Pune?", "preview"),
        ("hello", "chat"),
        ("how’s it going?", "chat"),
        ("What is my name?", "chat"),
        ("what time is it?", "time"),
        ("what day is it?", "date"),
        ("What's the latest release?", "preview"),
        ("search the web for pandas", "preview"),
        ("what was my latest project?", "chat"),
        ("/chat latest news", "chat"),
        ("/web astronomy", "web"),
        ("/web", "invalid"),
        ("/confirm something", "invalid"),
    ],
)
def test_route(text, action):
    assert route(text).action == action


@pytest.mark.parametrize("web,cloud", [(False, False), (False, True), (True, False)])
def test_no_permission_no_network_or_local_inference(web, cloud):
    app = runtime(web, cloud)
    app._research = Mock()
    for text in ["/web private", "latest news", "/confirm"]:
        assert app.respond(text).status == "error"
    app._research.assert_not_called()
    app.session.models.chat.generate.assert_not_called()


@pytest.mark.parametrize("other", ["/cancel", "/reset", "/help", "hello", "/time"])
def test_only_next_input_can_confirm(other):
    app = runtime(review=None)
    app._research = Mock()
    assert "interactive terminal" in app.respond("Search the web for pandas").result
    app.respond(other)
    assert app.respond("/confirm").status == "error"
    app._research.assert_not_called()


def test_web_isolation_and_citations(monkeypatch):
    app = runtime()
    app.respond("/chat private content")
    old = app.session.history.copy()
    app.session.memory = Mock()
    research = Mock(
        return_value=WebAgentResponse.model_validate(
            {
                "status": "partial",
                "needs_followup": True,
                "result": {
                    "summary": "Summary",
                    "key_points": ["One"],
                    "caveats": "Unconfirmed",
                    "sources": [
                        {
                            "title": "Article",
                            "url": "https://example.org/page",
                            "published": "2024-01-02",
                        }
                    ],
                },
            }
        )
    )
    monkeypatch.setattr(agent, "run_web_agent", research)
    answer = app.respond("latest headlines")
    research.assert_called_once_with("latest headlines", models=app.session.models, outbound=ANY)
    assert answer.status == "partial" and answer.needs_followup
    for item in (
        "Summary",
        "One",
        "Unconfirmed",
        "Article",
        "https://example.org/page",
        "2024-01-02",
    ):
        assert item in answer.result
    assert app.session.history == old and not app.session.memory.mock_calls
    assert app.respond("/confirm").status == "error"


def test_web_failure_does_not_break_local_chat(monkeypatch):
    app = runtime()
    monkeypatch.setattr(agent, "run_web_agent", Mock(side_effect=RuntimeError("secret")))
    answer = app.respond("/web check weather")
    assert answer.status == "error" and "secret" not in answer.result
    assert app.respond("/chat latest news").result == "local reply"


class ScriptedModel(FakeMessagesListChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def calls(name, count, start=0):
    return AIMessage(
        content="",
        tool_calls=[
            {"name": name, "args": {}, "id": f"call-{n}"} for n in range(start, start + count)
        ],
    )


@pytest.mark.parametrize("name,limit", [("get_datetime", 5), ("fetch_page", 3)])
def test_real_tool_loop_enforces_limits_before_dispatch(monkeypatch, name, limit):
    executed = []

    @tool(name)
    def counted() -> str:
        """Record a simulated tool invocation."""
        executed.append(1)
        return "example"

    monkeypatch.setattr(agent, name, counted)
    app = runtime()
    app.session.models.web = ScriptedModel(
        responses=[
            calls(name, limit),
            calls(name, 1, limit),
            calls(name, limit + 1),
        ]
    )
    response = app.respond("/web test")
    assert "tool limit" in response.result
    assert len(executed) == limit
    assert "tool limit" in app.respond("/web batch").result
    assert len(executed) == limit


def test_integrated_success_with_real_agent_and_local_tool(monkeypatch):
    @tool("web_search")
    def fake_search() -> str:
        """Return a local test result."""
        return "Article | https://example.org/page"

    monkeypatch.setattr(agent, "web_search", fake_search)
    app = runtime()
    payload = {
        "status": "success",
        "needs_followup": False,
        "result": {
            "summary": "Example result",
            "sources": [{"title": "Article", "url": "https://example.org/page"}],
        },
    }
    app.session.models.web = ScriptedModel(
        responses=[calls("web_search", 1), AIMessage(content=json.dumps(payload))]
    )
    answer = app.respond("whats the new on worlcup?")
    app.session.models.chat.generate.assert_not_called()
    assert answer.status == "success" and "https://example.org/page" in answer.result


@pytest.mark.parametrize("question", ["whta time is it?", "What tiem is it?", "What’s  the time?"])
def test_clock_typos_use_system_clock_without_model(question):
    app = runtime()
    app._research = Mock()
    answer = app.respond(question)
    assert answer.status == "success"
    assert len(answer.result.split()[0].split(":")) == 3
    app.session.models.chat.generate.assert_not_called()
    app._research.assert_not_called()


@pytest.mark.parametrize(
    "question,action",
    [
        ("what tide is it?", "preview"),
        ("what time was it?", "preview"),
        ("what time did I leave?", "chat"),
        ("/chat whta time is it?", "chat"),
    ],
)
def test_clock_router_preserves_other_questions(question, action):
    assert route(question).action == action


@pytest.mark.parametrize(
    "question", ["what is the time now?", "what time is it now?", "what time is it right now?"]
)
def test_current_local_time_variants(question):
    app = runtime(False, False)
    assert app.respond(question).status == "success"
    app.session.models.chat.generate.assert_not_called()


def test_city_time_followup_and_direct_request():
    app = runtime(False, False)
    assert app.respond("what time is it now in USA?").needs_followup
    assert "America/New_York" in app.respond("in New York").result
    assert "Asia/Tokyo" in app.respond("what time is it in Tokyo now?").result
    assert "America/New_York" in app.respond("what time is it in America/New_York?").result
    app.session.models.chat.generate.assert_not_called()


def test_unknown_city_uses_confirmed_web_fallback():
    app = runtime()
    app._research = Mock(return_value=AgentResponse[str](status="success", result="Research", needs_followup=False))
    app.respond("what time is it in an unknown city?")
    app._research.assert_called_once_with("What is the current local time in an unknown city?", ANY)
    app.session.models.chat.generate.assert_not_called()


@pytest.mark.parametrize(
    "question",
    [
        "whats the new on worlcup?",
        "Why does steel rust?",
        "Who designed the first compiler?",
        "what is the income of avengers domesday uptill now?",
        "How much has the film grossed up till now?",
        "How many votes has the bill received so far?",
        "What are its sales to date?",
        "What's the exchange rate as of today?",
        "What's the current box office for this movie?",
    ],
)
def test_public_running_totals_preview_web_and_preserve_exact_question(question):
    app = runtime()
    app._research = Mock(return_value=AgentResponse[str](status="success", result="Research", needs_followup=False))
    app.respond(question)
    app.session.models.chat.generate.assert_not_called()
    app._research.assert_called_once_with(question, ANY)


@pytest.mark.parametrize("question,local", [
    ("What is my income so far?", True),
    ("I had a rough morning", True),
    ("Tell me about plate tectonics", False),
    ("Can you check when my train leaves?", False),
    ("worlcup standings pls", False),
])
def test_ambiguous_input_uses_only_the_intent_label(question, local):
    app = runtime()
    app.session.models.chat.is_conversational.return_value = local
    app._research = Mock(return_value=AgentResponse[str](status="success", result="Research", needs_followup=False))
    answer = app.respond(question)
    app.session.models.chat.is_conversational.assert_called_once_with(question)
    if local:
        assert answer.result == "local reply"
    else:
        app._research.assert_called_once_with(question, ANY)
        app.session.models.chat.generate.assert_not_called()


def test_classifier_failure_previews_instead_of_guessing():
    from nova.models import ModelError
    app = runtime()
    app.session.models.chat.is_conversational.side_effect = ModelError("unavailable")
    app._research = Mock(return_value=AgentResponse[str](status="success", result="Research", needs_followup=False))
    app.respond("explain gravity")
    app._research.assert_called_once_with("explain gravity", ANY)
    app.session.models.chat.generate.assert_not_called()


def test_source_free_partial_answer_is_withheld():
    from nova.orchestrator import render_web
    answer = render_web(WebAgentResponse.model_validate({
        "status": "partial", "needs_followup": True,
        "result": {"summary": "The final is tomorrow.", "sources": []},
    }))
    assert answer.status == "error" and "tomorrow" not in answer.result


def test_fresh_question_with_web_disabled_does_not_guess():
    app = runtime(web=False, cloud=False)
    result = app.respond("How much money has the film made uptill now?")
    assert result.status == "error"
    assert "Web research is disabled" in result.result
    app.session.models.chat.generate.assert_not_called()


@pytest.mark.parametrize("question", [
    "Which workshop did I mention earlier?",
    "What was the repository I was working on?",
    "Remind me what I packed yesterday.",
    "Do you remember which city I moved to?",
    "What did I say about my bike?",
    "Could you remind me what I said about my bike?",
])
def test_personal_history_precedes_classifier(question):
    app = runtime()
    app.session.memory = Mock()
    app.session.memory.user_statements.return_value = []
    app.session.memory.retrieve_relevant.return_value = []
    answer = app.respond(question)
    app.session.models.chat.is_conversational.assert_not_called()
    app.session.memory.user_statements.assert_called_once()
    assert answer.needs_followup and app.pending is None


@pytest.mark.parametrize("web,cloud", [(False, False), (False, True), (True, False)])
def test_no_web_ambiguous_turn_is_local_and_disclosed(web, cloud):
    app = runtime(web, cloud)
    app._research = Mock()
    app.session.models.chat.is_conversational.return_value = False
    result = app.respond("I could use some ideas")
    assert result.status == "success" and "local reply" in result.result
    assert "web" in result.result.lower() and "off" in result.result.lower()
    assert app.pending is None
    app._research.assert_not_called()


@pytest.mark.parametrize("text", ["Open source is better for me.", "Close call today at work!"])
def test_ordinary_sentences_avoid_automation(text):
    app = runtime()
    app.automation.request = Mock(side_effect=AssertionError("unexpected automation"))
    app.session.models.chat.is_conversational.return_value = True
    assert route(text).action != "automation"
    assert app.respond(text).result == "local reply"


def test_configured_multiword_target_still_works(tmp_path):
    settings = Settings(automation={"enabled": True, "folders": {"my work folder": str(tmp_path)}})
    app = Orchestrator(ChatSession(ModelManager(settings)))
    windows = Mock(spec=Windows)
    windows.launch.return_value = "Folder launch requested."
    app.automation.windows = windows
    preview = app.respond("Open my work folder")
    assert preview.needs_followup and str(tmp_path) in preview.result
    windows.launch.assert_not_called()
    assert approve(app).result == "Folder launch requested."
    assert windows.launch.call_args.args[0].target == tmp_path


@pytest.mark.parametrize("text", [
    "close call today at work",
    "Had a close call on the way home",
    "Near miss yesterday at work",
])
def test_personal_incident_stays_local_with_web_enabled(text):
    app = runtime()
    app.session.models.chat.is_conversational.return_value = False
    app._research = Mock()
    assert app.respond(text).result == "local reply"
    assert app.pending is None
    app.session.models.chat.is_conversational.assert_not_called()
    app._research.assert_not_called()


def test_incident_lookup_still_previews_research():
    app = runtime()
    app._research = Mock(return_value=AgentResponse[str](status="success", result="Research", needs_followup=False))
    question = "What is the latest news about the close call at the airport?"
    app.respond(question)
    app._research.assert_called_once_with(question, ANY)
