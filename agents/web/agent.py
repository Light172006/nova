import logging
import re
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from langchain.agents import create_agent
from langchain.agents.middleware import ToolCallLimitMiddleware
from langchain.agents.middleware.tool_call_limit import ToolCallLimitExceededError
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from pydantic import ValidationError

from nova.models import ModelError, ModelManager
from nova.settings import load_settings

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


def create_web_agent(models: ModelManager | None = None):
    manager = models or ModelManager(load_settings())
    return create_agent(
        model=manager.web,
        tools=[get_datetime, web_search, fetch_page, wikipedia_lookup],
        system_prompt=load_system_prompt(),
        middleware=[
            ToolCallLimitMiddleware(run_limit=5, exit_behavior="error"),
            ToolCallLimitMiddleware(tool_name="fetch_page", run_limit=3, exit_behavior="error"),
        ],
    )


def parse_web_response(raw_text: str) -> WebAgentResponse:
    """Extract and validate a raw LLM reply into a WebAgentResponse."""
    json_str = extract_json_object(raw_text)
    return WebAgentResponse.model_validate_json(json_str)


def _format_validation_error(exc: ValidationError | ValueError) -> str:
    if isinstance(exc, ValidationError):
        parts = [
            f"{'.'.join(str(p) for p in err['loc']) or 'root'}: {err['msg']}"
            for err in exc.errors()
        ]
        summary = "; ".join(parts)
    else:
        summary = str(exc)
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
) -> WebAgentResponse:
    """Run the web agent, perform at most one JSON repair, and ground cited sources."""
    # Callers serialize the returned WebAgentResponse with `.model_dump(mode="json")`.
    try:
        if agent is None:
            manager = models or ModelManager(load_settings())
            agent = create_web_agent(manager)
            if repair_llm is None:
                repair_llm = manager.web.invoke
        state = agent.invoke({"messages": [{"role": "user", "content": query}]})
    except ToolCallLimitExceededError:
        return WebAgentResponse.failure("Research stopped at the tool limit. Try a narrower query.")
    except ImportError:
        return WebAgentResponse.failure("Install requirements-web.txt to enable web research.")
    except ModelError as exc:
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
        if repair_llm is not None:
            repaired_msg = repair_llm(repair_messages)
        else:
            return WebAgentResponse.failure("Could not produce a valid structured answer.")
        repaired_text = _extract_message_text(repaired_msg)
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
    try:
        manager = ModelManager(load_settings())
        agent = create_web_agent(manager)
    except ModelError as exc:
        raise SystemExit(str(exc)) from exc
    except Exception as exc:
        raise SystemExit(f"Check web settings and dependencies ({type(exc).__name__}).") from exc

    while True:
        query = input("You: ").strip()
        if query.lower() in {"exit", "quit"}:
            break
        if not query:
            continue

        response = run_web_agent(query, agent=agent, repair_llm=manager.web.invoke)
        print(response.model_dump_json())


if __name__ == "__main__":
    main()
