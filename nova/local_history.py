"""CLI access to local history and profile storage."""

import logging
import re
import sqlite3
from datetime import date

from .authorization import (
    Invocation,
    Operation,
    Rejected,
    StepPreview,
    credential_label,
    review_text,
)
from .contracts import AgentResponse
from .identity import question_key
from .journal import Journal
from .settings import ROOT, Settings
from .turn import checkpoint

logger = logging.getLogger(__name__)


def _response(text: str, *, error: bool = False) -> AgentResponse[str]:
    return AgentResponse[str](
        status="error" if error else "success", result=text, needs_followup=False
    )


def _profile_key(text: str) -> str:
    text = " ".join(text.casefold().split())
    if not re.fullmatch(r"[\w-]+(?: [\w-]+)*", text) or len(text) > 80:
        raise ValueError("Use a short profile key, such as name or favorite tea.")
    return question_key(f"what is my {text}") or text


class LocalHistory:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.journal = Journal(
            ROOT / "data" / "nova.sqlite3",
            settings.activity_retention_days,
            settings.activity_summary_months,
        )

    def record(
        self, capability: str, action: str, result: AgentResponse[str]
    ) -> AgentResponse[str]:
        checkpoint()
        self.record_outcome(capability, action, result.status)
        return result

    def record_outcome(self, capability: str, action: str, outcome: str) -> None:
        if self.settings.activity_enabled:
            try:
                self.journal.record(capability, action, outcome)
            except (OSError, sqlite3.Error):
                logger.warning("Could not save this activity. Check access to the data folder.")

    def activity(self, argument: str) -> AgentResponse[str]:
        if not self.settings.activity_enabled:
            return _response(
                "Enable activity_enabled in config/config.yaml to record activity.", error=True
            )
        argument = argument.casefold().strip()
        event = re.fullmatch(r"event #?([0-9]{1,18})", argument)
        period = re.fullmatch(
            r"(today|week|last week|month|last month)(?: ([1-9][0-9]{0,5}))?", argument
        )
        dated = re.fullmatch(
            r"(day|week|month) ([0-9]{4}-[0-9]{2}(?:-[0-9]{2})?)(?: ([1-9][0-9]{0,5}))?",
            argument,
        )
        try:
            if event:
                detail = self.journal.event(int(event[1]))
                return (
                    _response(detail)
                    if detail
                    else _response("No retained event with that ID.", error=True)
                )
            if period:
                return _response(self.journal.summary(period[1], int(period[2] or 1)))
            if dated:
                tier, stamp, page = dated.groups()
                if (tier == "month") != (len(stamp) == 7):
                    raise ValueError("Invalid activity date.")
                anchor = date.fromisoformat(stamp + "-01" if tier == "month" else stamp)
                return _response(
                    self.journal.summary(
                        "today" if tier == "day" else tier,
                        int(page or 1),
                        anchor=anchor,
                    )
                )
        except (ValueError, OverflowError):
            return _response(
                "Use YYYY-MM-DD for a day or week, and YYYY-MM for a month.", error=True
            )
        except (OSError, sqlite3.Error):
            return _response("Could not access the activity history.", error=True)
        return _response(
            "Use /activity today, /activity week, /activity month YYYY-MM, or /activity event ID.",
            error=True,
        )

    def profile(self, argument: str) -> AgentResponse[str]:
        if not self.settings.profile_enabled:
            return _response(
                "Enable profile_enabled in config/config.yaml to use the profile.", error=True
            )
        verb, _, rest = argument.strip().partition(" ")
        verb = verb.casefold()
        try:
            if verb == "show" and not rest:
                facts = self.journal.profile()
                return _response(
                    "\n".join(f"{key}: {value}" for key, value in facts.items())
                    or "No saved profile values."
                )
            if verb in {"set", "forget"}:
                return _response("Profile changes require a reviewed operation.", error=True)
            if verb == "get":
                _, value = self.journal.fact(_profile_key(rest))
                return _response(value if value is not None else "No saved profile value.")
        except ValueError as exc:
            return _response(str(exc), error=True)
        except (OSError, sqlite3.Error):
            return _response("Could not access the local profile.", error=True)
        return _response("Use /profile show, get KEY, set KEY = VALUE, or forget KEY.", error=True)

    def prepare_profile(self, argument: str) -> Operation | None:
        verb, _, rest = argument.strip().partition(" ")
        verb = verb.casefold()
        if verb not in {"set", "forget"}:
            return None
        if not self.settings.profile_enabled:
            raise Rejected("Enable profile_enabled in config/config.yaml to use the profile.")
        key, value = rest, None
        if verb == "set":
            key, sep, value = rest.partition("=")
            value = value.strip()
            if not sep or not value or len(value) > 500 or not value.isprintable():
                raise Rejected("Use /profile set KEY = VALUE, up to 500 printable characters.")
        key = _profile_key(key)
        if credential_label(key):
            raise Rejected("Profile changes cannot review credentials. Choose a different profile key.")
        journal = self.journal
        expected = journal.fact_snapshot(key)
        for candidate in (expected.value, value):
            if candidate is not None:
                review_text(candidate)

        def revalidate() -> None:
            if (not self.settings.profile_enabled or self.journal is not journal
                    or journal.fact_snapshot(key) != expected):
                raise Rejected("The local profile or saved value changed. Request a fresh preview.")

        preview = StepPreview(
            key,
            "Save this value to the persistent profile." if verb == "set"
            else "Remove this value from the persistent profile. Saved conversations are separate.",
            details=(("Profile database", str(expected.path)),
                     ("Current value", repr(expected.value) if expected.value is not None else "(none)"),
                     ("Proposed value", repr(value) if value is not None else "(remove)")),
        )
        return Operation(
            "profile", "set" if value is not None else "forget",
            (Invocation(preview, journal.set_fact, (key, value, expected)),),
            revalidate,
        )

    def answer_profile_question(self, text: str) -> AgentResponse[str] | None:
        if not self.settings.profile_enabled:
            return None
        key = question_key(text)
        if key is None:
            return None
        try:
            present, value = self.journal.fact(key)
        except (OSError, sqlite3.Error):
            return _response("Could not access the local profile.", error=True)
        if not present:
            return None
        if value is None:
            return _response(f"No saved profile value for {key}.")
        return _response(f"Your {key} is {value}.")
