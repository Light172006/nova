"""End-to-end personal recall after a separate process has saved synthetic turns."""
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from nova.chat import ChatSession
from nova.models import ModelError, ModelManager
from nova.ollama import LocalChat
from nova.orchestrator import Orchestrator
from nova.settings import Settings


def _runtime(chat, path):
    from agents.chat.memory import ConversationalMemory

    # Construct with all optional settings off. Never open the personal store.
    manager = ModelManager(Settings(local_model=chat.settings.local_model))
    manager.chat = chat
    session = ChatSession(manager)
    session.memory = ConversationalMemory(path)
    return Orchestrator(session)


def seed(chat, case, path):
    path.mkdir()
    runtime = _runtime(chat, path)
    for statement in case["statements"]:
        if runtime.respond(f"/chat {statement}").status != "success":
            raise ModelError("Could not generate the synthetic conversation.")
    if runtime.session.memory.count() != len(case["statements"]):
        raise ModelError("Could not persist the synthetic conversation.")


def query(chat, case, path):
    runtime = _runtime(chat, path)
    if runtime.session.memory.count() != len(case["statements"]):
        raise ModelError("The restarted store did not contain the expected turns.")
    response = runtime.respond(case["question"])
    correct = (
        response.status == "success" and not response.needs_followup
        and case["expected"] in response.result
    )
    return {"outcome": "correct" if correct else "recall miss", "answer": response.result}


def restart_case(chat, case, workspace):
    with TemporaryDirectory(dir=workspace) as root:
        path = Path(root) / "memory"
        # Both workers must exit before cleanup. Chroma can retain open index
        # files for the lifetime of a process, which prevents deletion on Windows.
        command = [
            sys.executable, "-m", "evaluation.restart", chat.settings.local_model,
            case["id"], str(path),
        ]
        for stage in ("seed", "query"):
            try:
                completed = subprocess.run(
                    [*command, stage], check=True, capture_output=True, timeout=600,
                )
            except subprocess.SubprocessError as exc:
                raise ModelError(
                    f"Restart {stage} failed. Check requirements-memory.txt, local Ollama and all-minilm."
                ) from exc
        return json.loads(completed.stdout)


if __name__ == "__main__":
    from .quality import load_cases

    model, case_id, store, stage = sys.argv[1:]
    fixture = next(item for item in load_cases("restart") if item["id"] == case_id)
    chat = LocalChat(Settings(local_model=model))
    if stage == "seed":
        seed(chat, fixture, Path(store))
    elif stage == "query":
        print(json.dumps(query(chat, fixture, Path(store))))
    else:
        raise SystemExit("Expected seed or query.")
