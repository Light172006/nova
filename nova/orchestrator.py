"""Fixed text workflows. Only an explicit web request can leave local chat."""

import re
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Literal

from .chat import ChatSession
from .contracts import AgentResponse
from .models import ModelError

if TYPE_CHECKING:
    from agents.web.schemas import WebAgentResponse

HELP = """Ask a question to chat locally.
/chat TEXT   Force local chat
/web QUERY   Research online with configured permissions
/confirm     Send the pending query
/cancel      Discard the pending query
/time  /date Show the local clock or date
/reset       Clear the session and pending query
/exit        Quit"""

_SEARCH = re.compile(
    r"^(?:please\s+)?(?:search (?:the )?(?:web|internet)(?: for)?|look up online|research online)\s+(.+)$",
    re.I,
)
_FRESH = re.compile(
    r"\b(?:latest|breaking news|weather (?:in|today|tomorrow|forecast)|news today|current (?:price|score|weather|news)|"
    r"today['’]s (?:news|weather|headlines)|right now|live scores?)\b",
    re.I,
)
_PERSONAL = re.compile(r"\b(?:my|mine|our|we|I|me|remember)\b", re.I)


_CLOCK_QUESTIONS = ("what time is it", "what is the time", "whats the time")


def _is_clock_question(text: str) -> bool:
    # Keep the clock subject and the entire question shape. Allow one
    # adjacent-letter swap in a longer word, such as "whta" or "tiem".
    words = text.replace("’", "'").replace("'", "").split()
    for question in _CLOCK_QUESTIONS:
        expected = question.split()
        if len(words) != len(expected):
            continue
        differences = [(word, target) for word, target in zip(words, expected) if word != target]
        if not differences:
            return True
        if len(differences) != 1:
            continue
        word, target = differences[0]
        if len(word) == len(target) and len(word) >= 4 and any(
            word[:i] + word[i + 1] + word[i] + word[i + 2 :] == target
            for i in range(len(word) - 1)
        ):
            return True
    return False


@dataclass(frozen=True)
class Plan:
    action: Literal[
        "chat", "web", "preview", "time", "date", "reset", "help", "cancel", "confirm", "invalid"
    ]
    text: str = ""


def route(text: str) -> Plan:
    text = text.strip()
    parts = text.split(maxsplit=1)
    if not parts:
        return Plan("invalid", "Enter a message.")
    command = parts[0].lower()
    if command in {"/chat", "/web"}:
        if len(parts) == 1:
            return Plan("invalid", f"Usage: {command} <text>")
        return Plan("web" if command == "/web" else "chat", parts[1])
    simple = text.lower().rstrip("?.!")
    if text.lower() in {"reset", "/reset"}:
        return Plan("reset")
    if simple == "/time" or _is_clock_question(simple):
        return Plan("time")
    if simple in {"/date", "what's today's date", "what is today's date", "what day is it"}:
        return Plan("date")
    if text.startswith("/"):
        return {"/confirm": Plan("confirm"), "/cancel": Plan("cancel"), "/help": Plan("help")}.get(
            text.lower(), Plan("invalid", "Unknown command. Type /help for available commands.")
        )
    search = _SEARCH.match(text)
    if search:
        return Plan("preview", search[1])
    if _FRESH.search(text) and not _PERSONAL.search(text):
        return Plan("preview", text)
    return Plan("chat", text)


def reply(text: str, *, error=False, followup=False) -> AgentResponse[str]:
    return AgentResponse[str](
        status="error" if error else "success", result=text, needs_followup=followup
    )


def render_web(response: "WebAgentResponse") -> AgentResponse[str]:
    result = response.result
    lines = [result.summary, *(f"- {point}" for point in result.key_points)]
    if result.caveats:
        lines.append(f"Caveats: {result.caveats}")
    if result.sources:
        lines.append("Sources")
        for i, source in enumerate(result.sources, 1):
            date = f" ({source.published})" if source.published != "unknown" else ""
            lines.append(f"[{i}] {source.title}{date}  {source.url}")
    return AgentResponse[str](
        status=response.status, result="\n".join(lines), needs_followup=response.needs_followup
    )


class Orchestrator:
    def __init__(self, session: ChatSession):
        self.session = session
        self.pending: str | None = None

    def _research(self, query: str) -> AgentResponse[str]:
        try:
            from agents.web.agent import run_web_agent

            return render_web(run_web_agent(query, models=self.session.models))
        except ImportError:
            return reply("Install requirements-web.txt to enable web research.", error=True)
        except ModelError as exc:
            return reply(str(exc), error=True)
        except Exception:
            return reply("Web research failed. Local chat is still available.", error=True)

    def respond(self, text: str) -> AgentResponse[str]:
        plan = route(text)
        pending, self.pending = self.pending, None
        if plan.action == "confirm":
            if pending is None:
                return reply("No pending query.", error=True)
            plan = Plan("web", pending)
        if plan.action == "cancel":
            return reply("Query cancelled." if pending else "No pending query.")
        if plan.action == "invalid":
            return reply(plan.text, error=True)
        if plan.action == "help":
            return reply(HELP)
        if plan.action == "reset":
            self.session.reset()
            return reply("Session cleared.")
        if plan.action == "time":
            return reply(datetime.now().astimezone().strftime("%H:%M:%S %Z"))
        if plan.action == "date":
            return reply(datetime.now().strftime("%A, %d %B %Y"))
        if plan.action == "chat":
            return self.session.respond(plan.text)

        settings = self.session.models.settings
        if not (settings.allow_web and settings.allow_cloud):
            return reply(
                "Web research is disabled. Enable allow_web and allow_cloud in your config "
                "or use /chat for a local answer.",
                error=True,
            )
        if plan.action == "preview":
            self.pending = plan.text
            return reply(
                f"Proposed web query: {plan.text}\n"
                "Use /confirm to send it to Gemini and web tools, or /cancel.",
                followup=True,
            )
        if plan.action == "web":
            return self._research(plan.text)
        return reply("Unsupported request.", error=True)
