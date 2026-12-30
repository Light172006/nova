"""Synthetic quality tasks that use production prompts and file editing."""

import ast
import csv
import io
import json
import random
import re
import tempfile
from collections import Counter
from pathlib import Path

from nova.chat import ChatSession
from nova.coding import CodeRequest, CodingError, WorkspaceEditor
from nova.models import ModelManager
from nova.ollama import ModelError
from nova.recall import Statement, evidence_prompt, rank_statements
from nova.source_format import SourceFormatError, check_new_source

from .restart import restart_case

CASES = Path(__file__).with_name("cases")


def load_cases(suite):
    return json.loads((CASES / f"{suite}-v1.json").read_text(encoding="utf-8"))


def recall_case(chat, case, _workspace):
    notes = [
        Statement(text, "synthetic", f"2026-01-{i:02}T00:00:00Z", str(i))
        for i, text in enumerate(case["sources"], 1)
    ]
    ranked = rank_statements(case["question"], notes, {}, None, limit=4)
    prompt, included = evidence_prompt(case["question"], None, ranked, budget=2048)
    pick = chat.select_source(prompt, len(included))
    selected = int(included[pick - 1].entry_id) if pick else 0
    expected = case["expected_source"]
    return {
        "outcome": "correct" if selected == expected else ("abstention" if not selected else "wrong source"),
        "selected_source": selected,
        "expected_source": expected,
        "included_sources": [row.entry_id for row in included],
    }


def _syntax(path, content):
    if path.suffix == ".py":
        return ast.dump(ast.parse(content))
    check_new_source(path.suffix, content.encode("utf-8"))
    # These fixtures contain simple expressions and quoted strings. Ignore
    # spacing outside tokens, while keeping the expected token text readable.
    return re.findall(r'"(?:\\.|[^"\\])*"|\w+|[^\s]', content)


def coding_case(chat, case, workspace):
    with tempfile.TemporaryDirectory(dir=workspace) as directory:
        path = Path(directory) / case["file"]
        path.write_bytes(case["before"].encode("utf-8"))
        editor = WorkspaceEditor(directory)
        line = case["line"]
        selector = "" if case.get("omit_range") else f":{line}-{case.get('end', line)}"
        request = CodeRequest.parse(f"{path.name}{selector} | {case['instruction']}")
        try:
            edit = editor.propose(request, chat)
            preview = edit.preview()
            if "reject" in case:
                return {"outcome": "unexpected preview"}
        except CodingError as exc:
            if ("reject" in case and case["reject"] in str(exc)
                    and path.read_bytes() == case["before"].encode("utf-8")):
                return {"outcome": "correct", "reason": str(exc)}
            return {"outcome": "edit rejected", "reason": str(exc)}
        original = path.read_bytes()
        result = (original[:edit.offset] + edit.after
                  + original[edit.offset + len(edit.before):]).decode("utf-8")
        try:
            correct = _syntax(path, result) == _syntax(path, case["expected"])
        except (SyntaxError, SourceFormatError):
            return {"outcome": "invalid syntax", "preview": preview}
        return {"outcome": "correct" if correct else "unexpected code", "preview": preview}


def persona_case(chat, case, _workspace):
    manager = ModelManager(chat.settings)
    manager.chat = chat
    session = ChatSession(manager)
    turns = []
    for prompt in case["turns"]:
        reply = session.respond(prompt)
        turns.append({"prompt": prompt, "response": reply.result, "status": reply.status})
    return {"outcome": "manual review", "turns": turns}


def quality_rows(suite, tag, chat, reason, runs, workspace):
    evaluate = {
        "recall": recall_case, "restart": restart_case,
        "coding": coding_case, "edits": coding_case, "persona": persona_case,
    }[suite]
    for repeat in range(1, runs + 1):
        for case in load_cases(suite):
            row = {"kind": suite, "id": case["id"], "model": tag, "run": repeat}
            if chat is None:
                yield {**row, "status": "not run", "reason": reason}
                continue
            try:
                result = evaluate(chat, case, workspace)
            except (ImportError, ModelError, OSError) as exc:
                yield {**row, "status": "not run", "reason": str(exc)}
            else:
                yield {**row, "status": "measured", **result}


def quality_report(rows):
    outcomes = Counter(row["outcome"] for row in rows if row["status"] == "measured")
    unavailable = Counter(row["reason"] for row in rows if row["status"] == "not run")
    return [
        *(f"- {outcome.capitalize()} — {count}." for outcome, count in sorted(outcomes.items())),
        *(f"- Not run — {reason} ({count} cases)." for reason, count in unavailable.items()),
    ]


def blind_sheet(rows, output):
    trials = {}
    for row in rows:
        if row["status"] == "measured":
            trials.setdefault((row["id"], row["run"]), []).append(row)
    if not trials:
        return False

    def hide_names(text):
        aliases = {"Gemma", "Qwen", *(row["model"] for row in rows)}
        pattern = "|".join(map(re.escape, sorted(aliases, key=len, reverse=True)))
        return re.sub(pattern, "[model]", text, flags=re.IGNORECASE)

    key = []
    sheet = io.StringIO(newline="")
    writer = csv.writer(sheet)
    width = max(map(len, trials.values()))
    columns = [f"Answer {i}" for i in range(1, width + 1)]
    scores = [f"{column} {criterion}" for column in columns
              for criterion in ("instructions (0–2)", "continuity (0–2)", "persona (0–2)")]
    writer.writerow(["Conversation", "Run", "Turn", "Prompt", *columns, *scores])
    for (case, run), versions in trials.items():
        random.SystemRandom().shuffle(versions)
        key.append({"conversation": case, "run": run, "answer_order": [row["model"] for row in versions]})
        for number, turn in enumerate(versions[0]["turns"], 1):
            answers = [hide_names(row["turns"][number - 1]["response"]) for row in versions]
            # Prevent a model's response from being interpreted as a spreadsheet formula.
            answers = ["'" + text if text.lstrip().startswith(("=", "+", "-", "@")) else text for text in answers]
            empty = [""] * (width - len(answers) + len(scores))
            writer.writerow([case, run, number, turn["prompt"], *answers, *empty])
    (output / "persona-blind.csv").write_bytes(sheet.getvalue().encode("utf-8-sig"))
    (output / "persona-key.json").write_text(json.dumps(key, indent=2) + "\n", encoding="utf-8")
    return True
