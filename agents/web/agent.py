import json
import logging
import re
from collections.abc import Callable
from contextlib import nullcontext
from datetime import datetime
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langsmith import tracing_context
from pydantic import ValidationError

from nova.authorization import Authorization, Rejected
from nova.models import ModelError, ModelManager
from nova.outbound import Outbound, provider_request
from nova.settings import config_revision, load_settings
from nova.turn import checkpoint

from .schemas import WebAgentResponse, extract_json_object, ground_sources
from .tools import fetch_page, get_datetime, web_search, wikipedia_lookup

logger = logging.getLogger("nova.web")

PROMPT_PATH = Path(__file__).with_name("persona_prompt.txt")
_URL_IN_OUTPUT_RE = re.compile(r"https?://[^\s<>\"'|]+")
_GROUNDING_TOOLS = frozenset({"web_search", "fetch_page", "wikipedia_lookup"})


def load_system_prompt() -> str:
    template = PROMPT_PATH.read_text(encoding="utf-8")
    current_dt = datetime.now().strftime("%Y-%m-%d %H:%M")
    return template.replace("{current_datetime}", current_dt)


class _ToolLimit(Exception):
    pass


class _WebAgent:
    def __init__(self, models: ModelManager):
        tools = [get_datetime, web_search, fetch_page, wikipedia_lookup]
        self.tools = {tool.name: tool for tool in tools}
        self.model = models.web.bind_tools(tools)

    def invoke(self, state: dict) -> dict:
        messages = [SystemMessage(content=load_system_prompt()), *state["messages"]]
        tool_count = fetch_count = 0
        for _ in range(6):
            purpose = "Continue research using this turn's tool results" if tool_count else "Start hosted research"
            with provider_request("gemini", purpose):
                response = self.model.invoke(messages)
            messages.append(response)
            calls = response.tool_calls
            if not calls:
                return {"messages": messages}
            tool_count += len(calls)
            fetch_count += sum(call["name"] == "fetch_page" for call in calls)
            if tool_count > 5 or fetch_count > 3:
                raise _ToolLimit
            for call in calls:
                checkpoint()
                tool = self.tools.get(call["name"])
                output = tool.invoke(call["args"]) if tool else "Unknown research tool."
                messages.append(ToolMessage(content=output, name=call["name"], tool_call_id=call["id"]))
        raise _ToolLimit


def create_web_agent(models: ModelManager | None = None):
    return _WebAgent(models or ModelManager(load_settings()))


def parse_web_response(raw_text: str) -> WebAgentResponse:
    """Extract and validate a raw LLM reply into a WebAgentResponse."""
    json_str = extract_json_object(raw_text)
    return WebAgentResponse.model_validate_json(json_str)


def _format_validation_error(exc: ValidationError | ValueError) -> str:
    if isinstance(exc, ValidationError):
        parts = [
            err["type"] for err in exc.errors(include_input=False, include_context=False)
        ]
        summary = "; ".join(parts)
    else:
        summary = "The reply did not contain a valid JSON object."
    return summary[:800]


def _collect_seen_urls(messages: list[Any]) -> set[str]:
    seen: set[str] = set()
    for msg in messages:
        if getattr(msg, "type", None) != "tool":
            continue
        if getattr(msg, "name", None) not in _GROUNDING_TOOLS:
            continue
        content = getattr(msg, "content", "")
        if not isinstance(content, str):
            content = str(content)
        for url in _URL_IN_OUTPUT_RE.findall(content):
            seen.add(url.rstrip(".,);]"))
    return seen


def _extract_message_text(msg: Any) -> str:
    if isinstance(msg, str):
        return msg
    text_attr = getattr(msg, "text", None)
    if text_attr is not None:
        return str(text_attr)
    return str(getattr(msg, "content", msg))


def run_web_agent(
    query: str,
    *,
    models: ModelManager | None = None,
    agent: Any | None = None,
    repair_llm: Callable[[list[Any]], Any] | None = None,
    outbound: Outbound | None = None,
) -> WebAgentResponse:
    """Run the web agent, perform at most one JSON repair, and ground cited sources."""
    with tracing_context(enabled=False), outbound.activate() if outbound else nullcontext():
        return _run_web_agent(query, models, agent, repair_llm, outbound)


def _run_web_agent(query, models, agent, repair_llm, outbound) -> WebAgentResponse:
    try:
        if outbound is not None:
            outbound.check()
        if agent is None:
            manager = models or ModelManager(load_settings())
            agent = create_web_agent(manager)
            if repair_llm is None:
                repair_llm = manager.web.invoke
        state = agent.invoke({"messages": [{"role": "user", "content": query}]})
    except _ToolLimit:
        return WebAgentResponse.failure("Research stopped at the tool limit. Try a narrower query.")
    except ImportError:
        return WebAgentResponse.failure("Install requirements-web.txt to enable web research.")
    except (ModelError, Rejected) as exc:
        return WebAgentResponse.failure(str(exc))
    except Exception as exc:
        logger.warning("Web agent invocation failed: %s", type(exc).__name__)
        return WebAgentResponse.failure("Could not produce a valid structured answer.")

    messages = state.get("messages") or []
    raw_text = _extract_message_text(messages[-1]) if messages else ""
    seen_urls = _collect_seen_urls(messages)

    try:
        parsed = parse_web_response(raw_text)
        return ground_sources(parsed, seen_urls)
    except (ValidationError, ValueError) as exc:
        condensed_error = _format_validation_error(exc)
        logger.warning("Web agent output failed validation.")

    repair_messages = [
        SystemMessage(content=load_system_prompt()),
        HumanMessage(content=query),
        AIMessage(content=raw_text[:2000]),
        HumanMessage(
            content=(
                f"Validation errors: {condensed_error}\n"
                "Your previous reply failed validation. Reply again with ONLY the corrected JSON object."
            )
        ),
    ]

    try:
        if repair_llm is None:
            return WebAgentResponse.failure("Could not produce a valid structured answer.")
        if outbound is None:
            repaired_msg = repair_llm(repair_messages)
        else:
            with provider_request("gemini", "Repair the structured research reply"):
                repaired_msg = repair_llm(repair_messages)
        repaired_text = _extract_message_text(repaired_msg)
    except Rejected as exc:
        return WebAgentResponse.failure(str(exc))
    except Exception as exc:
        logger.warning("Web agent repair call failed: %s", type(exc).__name__)
        return WebAgentResponse.failure("Could not produce a valid structured answer.")

    try:
        parsed = parse_web_response(repaired_text)
        return ground_sources(parsed, seen_urls)
    except (ValidationError, ValueError):
        logger.warning("Web agent repair output failed validation.")
        return WebAgentResponse.failure("Could not produce a valid structured answer.")


def main() -> None:
    from nova.console_review import ConsoleReview
    from nova.local_history import LocalHistory

    try:
        current_config = config_revision()
        manager = ModelManager(load_settings())
        agent = create_web_agent(manager)
    except ModelError as exc:
        raise SystemExit(str(exc)) from exc
    except Exception as exc:
        raise SystemExit(f"Check web settings and dependencies ({type(exc).__name__}).") from exc

    history = LocalHistory(manager.settings)

    def revision():
        return manager.settings.model_dump_json(), current_config()

    authorization = Authorization(revision, audit=history.record_outcome)
    console = ConsoleReview()
    try:
        while True:
            try:
                query = console.read()
            except (EOFError, KeyboardInterrupt):
                break
            if query.lower() in {"exit", "quit", "/exit"}:
                break
            if not query:
                continue
            turn = authorization.begin_turn()
            try:
                flow = Outbound(authorization, turn, revision(), lambda: manager.settings, console.decide)
                response = run_web_agent(query, agent=agent, repair_llm=manager.web.invoke, outbound=flow)
            except Rejected as exc:
                response = WebAgentResponse.failure(str(exc))
            except KeyboardInterrupt:
                authorization.cancel(turn)
                response = WebAgentResponse.failure("Research interrupted.")
            finally:
                authorization.end_turn(turn)
            print(json.dumps(response.model_dump(mode="json")))
    finally:
        authorization.close()


if __name__ == "__main__":
    main()
