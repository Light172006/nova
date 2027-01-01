"""Session-local authorization for reviewed effects and disclosures."""

import os
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum
from secrets import token_urlsafe
from threading import Lock
from time import monotonic
from typing import Literal

from .turn import current

APPROVAL_SECONDS = 120

Outcome = Literal[
    "requested", "approved", "denied", "cancelled", "expired", "invalidated",
    "executed", "execution failed", "partially completed", "outcome unknown",
    "dispatch attempted", "completed", "failed", "cancelled before dispatch",
    "cancelled after dispatch",
]
Action = Literal[
    "open", "close", "routine", "volume", "mute", "move", "shutdown",
    "create", "edit", "set", "forget", "gemini", "tavily", "wikipedia", "page",
]
Capability = Literal["automation", "coding", "profile", "outbound"]
Revision = tuple[str, str]


class Rejected(RuntimeError):
    """A safe explanation of why the operation could not begin."""


class ExecutionFailed(RuntimeError):
    """A known failure with a safe explanation."""


class UnknownOutcome(RuntimeError):
    """An effect may have occurred. The caller must inspect before trying again."""


class PartialCompletion(RuntimeError):
    """Some actions in a single executor were dispatched before it stopped."""


class _ReviewStopped(Rejected):
    def __init__(self, outcome: Literal["cancelled", "expired"], message: str):
        super().__init__(message)
        self.outcome = outcome


class Decision(Enum):
    APPROVE = "approve"
    DENY = "deny"
    CANCEL = "cancel"


_SECRET = re.compile(
    r"(?i)(?:\b(?:api[ _-]?key|access[ _-]?token|auth[ _-]?token|password|passwd|"
    r"client[ _-]?secret|secret[ _-]?key|authorization|private[ _-]?key|"
    r"gemini_api_key|tavily_api_key|token|secret|credential[s]?)\b)"
)
_SECRET_ASSIGNMENT = re.compile(
    r"""(?im)^\s*[+\- ]*\s*(?:export\s+)?['"]?[\w.-]*(?:password|secret|api[_-]?key|access[_-]?token|"""
    r"""auth[_-]?token|credential)[\w.-]*['"]?\s*[:=]"""
    r"""|-----BEGIN [A-Z ]*PRIVATE KEY-----|\bbearer\s+[\w.-]{8,}"""
    r"""|\b(?:sk-[\w-]{16,}|AIza[\w-]{20,}|gh[pousr]_[\w-]{16,}|AKIA[A-Z0-9]{16})\b"""
    r"""|https?://[^\s/]+:[^\s/]+@"""
)


def credential_label(value: str) -> bool:
    return bool(_SECRET.search(value))


def review_text(value: str, *, multiline: bool = False) -> None:
    """Reject unsafe terminal text or recognizable credentials before review."""
    allowed = "\n\t" if multiline else ""
    if any(char not in allowed and unicodedata.category(char)[0] == "C" for char in value):
        raise Rejected("The preview contains unsafe characters. Change the target or input and try again.")
    if any(char in value for char in ("\u2028", "\u2029")):
        raise Rejected("The preview contains unsafe line separators. Change the input and try again.")
    if _SECRET_ASSIGNMENT.search(value) or any(
        secret and len(secret) >= 4 and secret in value
        for name, secret in os.environ.items()
        if re.search(r"(?i)key|token|secret|password|credential|authorization|cookie", name)
    ):
        raise Rejected("The preview may expose a credential. Remove it from the proposed change and try again.")


@dataclass(frozen=True)
class StepPreview:
    target: str
    consequence: str
    arguments: tuple[str, ...] = ()
    details: tuple[tuple[str, str], ...] = ()
    diff: str = ""

    def validate(self) -> None:
        if (type(self.arguments) is not tuple or type(self.details) is not tuple
                or any(type(pair) is not tuple or len(pair) != 2 for pair in self.details)):
            raise Rejected("This operation could not produce an immutable preview.")
        for value in (self.target, self.consequence, *self.arguments):
            review_text(value)
        if any(credential_label(arg) for arg in self.arguments):
            raise Rejected("Launch arguments may expose a credential. Remove those arguments and try again.")
        for label, value in self.details:
            review_text(label)
            review_text(value)
        review_text(self.diff, multiline=True)


@dataclass(frozen=True)
class Preview:
    capability: Capability
    action: Action
    steps: tuple[StepPreview, ...]

    def render(self) -> str:
        output = [f"Review {self.action}"]
        for index, step in enumerate(self.steps, 1):
            prefix = f"{index}. " if len(self.steps) > 1 else ""
            output.extend((f"{prefix}{step.target}", step.consequence))
            if step.arguments:
                output.append(f"Arguments {list(step.arguments)!r}")
            output.extend(f"{label} = {value}" for label, value in step.details)
            if step.diff:
                output.append(step.diff)
        return "\n".join(output)


@dataclass(frozen=True)
class Review:
    session_id: str
    turn_id: int
    operation_id: str
    approval_id: str
    expires_at: float
    preview: Preview


@dataclass(frozen=True)
class Result:
    outcome: Outcome
    message: str
    steps_completed: int = 0


class _Permit:
    """One call to one executor with the exact immutable arguments."""

    def __init__(self, executor: Callable, args: tuple, checkpoint: Callable[[], None],
                 dispatch: Callable[[], None]):
        self._invocation: tuple[Callable, tuple] | None = (executor, args)
        self._lock = Lock()
        self.checkpoint = checkpoint
        self.dispatch = dispatch

    def claim(self, executor: Callable, args: tuple) -> None:
        with self._lock:
            if self._invocation != (executor, args):
                raise Rejected("This operation requires a valid user approval.")
            self._invocation = None
        self.checkpoint()


def require_permit(permit: _Permit | None, executor: Callable, *args: object) -> _Permit:
    if type(permit) is not _Permit:
        raise Rejected("This operation requires a valid user approval.")
    permit.claim(executor, args)
    return permit


@dataclass(frozen=True)
class Invocation:
    """Trusted adapters provide immutable arguments to a guarded executor."""

    preview: StepPreview
    executor: Callable[..., str]
    args: tuple


@dataclass(frozen=True)
class Operation:
    capability: Capability
    action: Action
    steps: tuple[Invocation, ...]
    revalidate: Callable[[], None]


@dataclass(frozen=True)
class _Pending:
    review: Review
    operation: Operation = field(repr=False)
    revision: Revision = field(repr=False)


class Authorization:
    """Single-session policy. Only trusted input adapters call decide."""

    def __init__(
        self, revision: Callable[[], Revision], *,
        audit: Callable[[str, str, Outcome], None] = lambda *_: None,
        clock: Callable[[], float] = monotonic,
    ):
        self._revision = revision
        self._audit = audit
        self._clock = clock
        self._lock = Lock()
        self._session = token_urlsafe(24)
        self._turn = 0
        self._pending: _Pending | None = None
        self._running: _Pending | None = None
        self._closed = False

    @property
    def pending(self) -> Review | None:
        with self._lock:
            return self._pending.review if self._pending is not None else None

    def _discard(self, outcome: Outcome) -> None:
        if self._pending is not None:
            pending, self._pending = self._pending, None
            if self._clock() >= pending.review.expires_at:
                outcome = "expired"
            if outcome == "cancelled" and pending.review.preview.capability == "outbound":
                outcome = "cancelled before dispatch"
            self._record(pending.review.preview, outcome)

    def _record(self, preview: Preview, outcome: Outcome) -> None:
        if turn := current.get():
            if outcome == "dispatch attempted":
                turn.disclosed = True
            elif outcome in ("executed", "partially completed", "outcome unknown", "cancelled after dispatch"):
                turn.effect = outcome
        self._audit(preview.capability, preview.action, outcome)

    def begin_turn(self) -> int:
        with self._lock:
            self._turn += 1
            self._discard("invalidated")
            return self._turn

    def cancel(self, turn_id: int | None = None) -> None:
        with self._lock:
            if turn_id is None or turn_id == self._turn:
                self._turn += 1
                self._discard("cancelled")

    def end_turn(self, turn_id: int) -> None:
        with self._lock:
            if turn_id == self._turn:
                self._turn += 1
                self._discard("invalidated")

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._discard("invalidated")

    @staticmethod
    def _interrupted() -> bool:
        active = current.get()
        return active is not None and active.stopped.is_set()

    def _check_turn(self, turn_id: int, revision: Revision) -> None:
        if self._closed or turn_id != self._turn or self._interrupted():
            raise _ReviewStopped("cancelled", "Operation cancelled.")
        if self._revision() != revision:
            raise Rejected("Permissions or settings changed. Request a fresh preview.")

    def check_turn(self, turn_id: int, revision: Revision) -> None:
        with self._lock:
            self._check_turn(turn_id, revision)

    def prepare(self, turn_id: int, operation: Operation, revision: Revision) -> Review:
        if type(operation.steps) is not tuple or any(
            type(step.args) is not tuple for step in operation.steps
        ):
            raise Rejected("This operation could not produce an immutable snapshot.")
        preview = Preview(operation.capability, operation.action, tuple(
            step.preview for step in operation.steps
        ))
        if not preview.steps:
            raise Rejected("There is no operation to review.")
        if operation.capability == "outbound" and len(operation.steps) != 1:
            raise Rejected("Review each outbound request separately.")
        for step in preview.steps:
            step.validate()
        operation.revalidate()
        with self._lock:
            if self._closed or turn_id != self._turn or self._interrupted() or self._running is not None:
                raise Rejected("This turn is no longer available for review. Start a new turn.")
            if self._revision() != revision:
                raise Rejected("Permissions or settings changed. Request a fresh preview.")
            self._discard("invalidated")
            review = Review(
                self._session, turn_id, token_urlsafe(16), token_urlsafe(24),
                self._clock() + APPROVAL_SECONDS, preview,
            )
            self._pending = _Pending(review, operation, revision)
            self._record(preview, "requested")
            return review

    def decide(self, review: Review, decision: Decision) -> Result:
        with self._lock:
            pending = self._pending
            if (self._closed or pending is None or self._running is not None
                    or pending.review != review or type(decision) is not Decision):
                return Result("invalidated", "No matching pending approval. Request a fresh preview.")
            if self._clock() >= review.expires_at:
                self._discard("expired")
                return Result("expired", "Approval expired. Request a fresh preview.")
            if decision is not Decision.APPROVE:
                outcome: Outcome = "denied" if decision is Decision.DENY else "cancelled"
                self._discard(outcome)
                if outcome == "cancelled" and review.preview.capability == "outbound":
                    return Result("cancelled before dispatch", "Disclosure cancelled before dispatch.")
                return Result(outcome, f"Operation {outcome}.")
            self._pending = None
            self._running = pending

        result = Result("invalidated", "Approval could not be used. Request a fresh preview.")
        try:
            result = self._execute(pending)
            return result
        finally:
            with self._lock:
                self._running = None
                self._record(review.preview, result.outcome)

    def _check_active(self, pending: _Pending) -> None:
        if self._closed or pending.review.turn_id != self._turn or self._interrupted():
            raise _ReviewStopped("cancelled", "Operation cancelled.")
        if self._clock() >= pending.review.expires_at:
            raise _ReviewStopped("expired", "Approval expired. Request a fresh preview.")
        if self._running is not pending or self._revision() != pending.revision:
            raise Rejected("Permissions or settings changed. Request a fresh preview.")

    def _execute(self, pending: _Pending) -> Result:
        completed: list[str] = []
        review, operation = pending.review, pending.operation
        dispatching = False
        dispatched = False
        outbound = operation.capability == "outbound"

        def checkpoint() -> None:
            with self._lock:
                self._check_active(pending)

        def dispatch() -> None:
            nonlocal dispatched
            with self._lock:
                self._check_active(pending)
                if dispatched or not outbound:
                    raise Rejected("This request cannot be dispatched again.")
                operation.revalidate()
                self._check_active(pending)
                self._record(review.preview, "dispatch attempted")
                dispatched = True

        try:
            for step in operation.steps:
                operation.revalidate()
                with self._lock:
                    self._check_active(pending)
                    if not completed:
                        self._record(review.preview, "approved")
                    # Claim the dispatch under the same lock as close/cancel.
                    dispatching = True
                permit = _Permit(step.executor, step.args, checkpoint, dispatch)
                completed.append(step.executor(*step.args, permit=permit))
                dispatching = False
        except _ReviewStopped as exc:
            if not outbound:
                return self._stopped(exc.outcome, str(exc), completed)
            message = str(exc)
            if dispatched and exc.outcome == "expired":
                message += " A DNS lookup may already have disclosed the website name."
            result = Result(exc.outcome, message)
        except Rejected as exc:
            if not outbound:
                return self._stopped("invalidated", str(exc), completed)
            message = str(exc)
            if dispatched:
                message += " Request data may already have been disclosed."
            result = Result("failed" if dispatched else "invalidated", message)
        except ExecutionFailed as exc:
            if not outbound:
                return self._stopped("execution failed", str(exc), completed)
            result = Result("failed", str(exc))
        except PartialCompletion as exc:
            return Result("partially completed", "\n".join([*completed, str(exc)]), len(completed))
        except UnknownOutcome as exc:
            return Result("outcome unknown", "\n".join([*completed, str(exc)]), len(completed))
        except KeyboardInterrupt:
            if outbound:
                self.cancel(review.turn_id)
                result = Result("cancelled", "Operation cancelled.")
            elif dispatching:
                message = "Outcome unknown. Check the target before requesting this action again."
                return Result("outcome unknown", "\n".join([*completed, message]), len(completed))
            else:
                return self._stopped("invalidated", "Could not revalidate the operation. Request a fresh preview.", completed)
        except Exception:
            if outbound:
                result = Result(
                    "outcome unknown" if dispatched else "invalidated",
                    "Disclosure outcome unknown. The provider may have received it."
                    if dispatched else "Could not validate the outbound request.",
                )
            elif dispatching:
                message = "Outcome unknown. Check the target before requesting this action again."
                return Result("outcome unknown", "\n".join([*completed, message]), len(completed))
            else:
                return self._stopped("invalidated", "Could not revalidate the operation. Request a fresh preview.", completed)
        else:
            if not outbound:
                return Result("executed", "\n".join(completed), len(completed))
            result = Result("completed", completed[0]) if dispatched else Result(
                "invalidated", "The outbound executor did not claim dispatch.",
            )
        with self._lock:
            if self._closed or review.turn_id != self._turn or self._interrupted():
                if dispatched:
                    return Result("cancelled after dispatch", "Cancelled after dispatch. The provider may have received the disclosure.")
                return Result("cancelled before dispatch", "Disclosure cancelled before dispatch.")
        return result

    @staticmethod
    def _stopped(outcome: Outcome, message: str, completed: list[str]) -> Result:
        if completed:
            return Result("partially completed", "\n".join([*completed, message]), len(completed))
        return Result(outcome, message)
