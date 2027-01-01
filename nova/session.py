"""One synchronous workflow per session. Only the work thread enters the orchestrator."""

from dataclasses import dataclass
from enum import Enum, auto
from secrets import token_urlsafe
from threading import Event
from time import monotonic

from .authorization import Decision, Review
from .console_review import DECISIONS
from .orchestrator import Orchestrator, reply
from .turn import Turn, current


def desktop_session(settings, review, *, synthetic=False):
    """Until native review and D2 clearance, expose only nonpersistent local work."""
    from .chat import ChatSession
    from .automation_config import AutomationSettings
    from .models import ModelManager
    from .settings import ROOT, Settings

    local = Settings(
        local_model=settings.local_model,
        context_tokens=settings.context_tokens,
        max_new_tokens=settings.max_new_tokens,
        automation=AutomationSettings(
            enabled=synthetic,
            folders={"nova-synthetic-fixture": str(ROOT / "desktop" / "protocol")} if synthetic else {},
        ),
    )
    runtime = Orchestrator(
        ChatSession(ModelManager(local), persona=None), review_disclosure=review
    )
    return SessionController(runtime, review_local=review)


class Origin(Enum):
    TERMINAL = auto()
    REDIRECTED = auto()
    SPEECH = auto()
    DESKTOP = auto()


@dataclass(frozen=True)
class Pages:
    review: Review
    revision: str
    blocks: tuple[str, ...]

    @classmethod
    def prepare(cls, review):
        text = review.preview.render()
        if len(text) > 4096 * 128:
            raise ValueError("Review too large")
        return cls(
            review,
            token_urlsafe(24),
            tuple(text[i : i + 4096] for i in range(0, len(text), 4096)),
        )


class ReviewWait:
    """Single assignment by a serialized trusted control adapter."""

    def __init__(self, review):
        self.pages = Pages.prepare(review)
        self.next_page = 0
        self.done = Event()
        self.choice = Decision.CANCEL

    def page(self, index):
        if (
            self.done.is_set()
            or not 0 <= index <= self.next_page
            or index >= len(self.pages.blocks)
        ):
            raise ValueError("Unavailable page")
        self.next_page = max(self.next_page, index + 1)
        return self.pages.blocks[index]

    def resolve(self, decision: Decision):
        if self.done.is_set() or monotonic() >= self.pages.review.expires_at:
            return "expired"
        if decision is Decision.APPROVE and self.next_page != len(self.pages.blocks):
            return "incomplete"
        self.choice = decision
        self.done.set()
        return None

    def wait(self):
        self.done.wait(max(0, self.pages.review.expires_at - monotonic()))
        return self.choice


class SessionController:
    def __init__(self, runtime: Orchestrator, *, review_local=None):
        self.review_local = review_local
        self.runtime = runtime

    def respond(self, text, origin: Origin, *, review=None, turn: Turn | None = None):
        decision = DECISIONS.get(text.strip().casefold())
        if origin is Origin.DESKTOP:
            if turn is None or decision:
                return reply("A trusted review is required.", error=True)
            token = current.set(turn)
            try:
                turn.check()
                response = self.runtime.respond(text)
                turn.check()
                if pending := self.runtime.authorization.pending:
                    # Local operations also pause on the work thread. Never forward
                    # the CLI's formatted operation preview as a visible answer.
                    decide = self.review_local
                    if decide is None:
                        self.runtime.cancel()
                        return reply("Native review unavailable.", error=True)
                    return self.runtime.decide_local(pending, decide(pending))
                # A draft requires a distinct trusted release path.
                if self.runtime.pending is not None:
                    self.runtime.cancel()
                    return reply("Trusted review is required to release a draft.", error=True)
                return response
            finally:
                if turn.stopped.is_set():
                    self.runtime.cancel()
                current.reset(token)
        if review is not None and decision is not None:
            if origin is Origin.TERMINAL:
                return self.runtime.decide_local(review, decision)
            self.runtime.cancel()
            return reply(
                "Use an interactive terminal to decide on this local action.",
                error=True,
            )
        return self.runtime.respond(text)
