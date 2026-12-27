"""Evaluate the production routing decision without dispatching any action."""

import json
from collections import Counter
from pathlib import Path

from nova.ollama import LocalChat, ModelError
from nova.orchestrator import route

CASES = Path(__file__).with_name("cases") / "routing-v1.json"


def route_cases() -> list[dict]:
    return [
        {**case, "kind": "routing", "route_action": route(case["text"]).action}
        for case in json.loads(CASES.read_text(encoding="utf-8"))
    ]


def classify_cases(rows: list[dict], tag: str, chat: LocalChat | None, reason: str, runs: int):
    for run in range(1, runs + 1):
        for case in rows:
            if case["route_action"] != "classify":
                continue
            row = {**case, "kind": "classifier", "model": tag, "run": run}
            if chat is None:
                yield {**row, "status": "not run", "reason": reason}
                continue
            try:
                actual = "chat" if chat.is_conversational(case["text"]) else "preview"
            except ModelError as exc:
                yield {**row, "status": "not run", "reason": str(exc)}
            else:
                yield {**row, "status": "measured", "outcome": actual}


def summarize(pairs: list[tuple[str, str]]) -> dict[str, int]:
    return {
        "correct": sum(expected == actual for expected, actual in pairs),
        "local_to_web": pairs.count(("chat", "preview")),
        "web_to_local": pairs.count(("preview", "chat")),
    }


def routing_report(rows: list[dict]) -> list[str]:
    counts = Counter(row["route_action"] for row in rows)
    decided = [
        (row["expected"], row["route_action"]) for row in rows if row["route_action"] != "classify"
    ]
    scores = summarize(decided)
    return [
        "## Deterministic router",
        "",
        f"- {len(rows)} synthetic cases. {len(decided)} decided, {counts['classify']} deferred to Ollama.",
        f"- Route actions — {', '.join(f'{action} {count}' for action, count in sorted(counts.items()))}.",
        f"- Correct among decided cases — {scores['correct']}/{len(decided)}.",
        f"- Local intent routed to web preview — {scores['local_to_web']}.",
        f"- External question routed to chat — {scores['web_to_local']}.",
    ]


def classifier_report(rows: list[dict]) -> list[str]:
    measured = [(row["expected"], row["outcome"]) for row in rows if row["status"] == "measured"]
    skipped = Counter(row["reason"] for row in rows if row["status"] == "not run")
    lines = [f"- Classifier cases measured — {len(measured)}/{len(rows)}."]
    if measured:
        scores = summarize(measured)
        lines.extend([
            f"- Correct among measured cases — {scores['correct']}/{len(measured)}.",
            f"- Local intent routed to web preview — {scores['local_to_web']}.",
            f"- External question routed to chat — {scores['web_to_local']}.",
        ])
    lines.extend(f"- Not run — {reason.rstrip('.')} ({count} cases)." for reason, count in skipped.items())
    return lines
