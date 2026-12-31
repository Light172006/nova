"""Trusted synchronous disclosure decisions from the interactive console."""

import sys
import unicodedata

from .authorization import APPROVAL_SECONDS, Decision, Review

DECISIONS = {
    "/confirm": Decision.APPROVE,
    "/deny": Decision.DENY,
    "/cancel": Decision.CANCEL,
}


def terminal_text(value: str) -> str:
    return "".join(
        char.encode("unicode_escape").decode("ascii")
        if char not in "\n\t" and unicodedata.category(char) in {"Cc", "Cf", "Cs"}
        else char
        for char in value
    )


class ConsoleReview:
    def __init__(self) -> None:
        self._next_input: str | None = None

    def read(self) -> str:
        queued, self._next_input = self._next_input, None
        return queued if queued is not None else input("You: ").strip()

    def decide(self, review: Review) -> Decision:
        if not sys.stdin.isatty() or not sys.stdout.isatty():
            print("Use an interactive terminal to review outbound disclosures.")
            return Decision.CANCEL
        print(review.preview.render(), flush=True)
        answer = input(
            f"Within {APPROVAL_SECONDS} seconds, type /confirm, /deny, or /cancel: "
        ).strip()
        decision = DECISIONS.get(answer.casefold())
        if decision is None:
            self._next_input = answer or None
            return Decision.CANCEL
        return decision
