import argparse
import logging
from pathlib import Path

import yaml
from pydantic import ValidationError

from .chat import PERSONA, ChatSession
from .models import ModelManager
from .orchestrator import Orchestrator
from .settings import load_settings


def main(persona: Path | None = PERSONA) -> None:
    parser = argparse.ArgumentParser(description="Nova text assistant")
    parser.add_argument("--config", type=Path, help="YAML settings file")
    parser.add_argument("--text", action="store_true", help="start in text mode (default)")
    parser.add_argument(
        "--memory",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="enable or disable persistent local conversation memory",
    )
    parser.add_argument(
        "--debug-memory",
        action="store_true",
        help="print retrieval counts and decisions without transcript text",
    )
    args = parser.parse_args()
    if args.debug_memory:
        logging.basicConfig(format="%(message)s")
        logging.getLogger("nova.chat").setLevel(logging.DEBUG)
    try:
        settings = load_settings(args.config)
        if args.memory is not None:
            settings = settings.model_copy(update={"memory_enabled": args.memory})
        session = ChatSession(ModelManager(settings), persona=persona)
    except ValidationError as exc:
        parser.error(str(exc.errors(include_input=False, include_url=False)))
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        parser.error(f"Cannot read config or persona ({type(exc).__name__}). Check paths and YAML.")
    runtime = Orchestrator(session)
    print(f"Nova | Ollama | {settings.local_model} | /help or /exit")
    print(
        "Local memory enabled. /reset keeps saved exchanges."
        if session.memory is not None
        else "Session only. No persistent memory."
    )
    while True:
        try:
            text = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if text.lower() in {"exit", "quit", "/exit"}:
            break
        if text:
            reply = runtime.respond(text)
            label = {"success": "Nova", "partial": "Nova (partial)", "error": "Error"}
            print(f"{label[reply.status]}:", reply.result)


if __name__ == "__main__":
    main()
