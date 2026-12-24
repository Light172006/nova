"""CLI access to local history and profile storage."""

import logging
import re
import sqlite3
from datetime import date

from .contracts import AgentResponse
from .identity import question_key
from .journal import Journal
from .settings import ROOT, Settings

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
        if self.settings.activity_enabled:
            try:
                self.journal.record(capability, action, result.status)
            except (OSError, sqlite3.Error):
                logger.warning("Could not save this activity. Check access to the data folder.")
        return result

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
            if verb == "set":
                key, sep, value = rest.partition("=")
                value = value.strip()
                if not sep or not value or len(value) > 500 or not value.isprintable():
                    return _response(
                        "Use /profile set KEY = VALUE, up to 500 printable characters.", error=True
                    )
                self.journal.set_fact(_profile_key(key), value)
                return _response("Saved profile value.")
            if verb == "forget":
                self.journal.set_fact(_profile_key(rest), None)
                return _response(
                    "Removed profile value. Conversation transcripts are stored separately."
                )
            if verb == "get":
                _, value = self.journal.fact(_profile_key(rest))
                return _response(value if value is not None else "No saved profile value.")
        except ValueError as exc:
            return _response(str(exc), error=True)
        except (OSError, sqlite3.Error):
            return _response("Could not access the local profile.", error=True)
        return _response("Use /profile show, get KEY, set KEY = VALUE, or forget KEY.", error=True)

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
