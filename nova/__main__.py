import argparse
import logging
from pathlib import Path

import yaml
from pydantic import ValidationError

from .chat import PERSONA, ChatSession
from .models import ModelManager
from .settings import load_settings


def main(persona: Path | None = PERSONA) -> None:
    parser = argparse.ArgumentParser(description="Nova local text chat")
    parser.add_argument("--config", type=Path, help="YAML settings file")
    parser.add_argument("--text", action="store_true", help="start in text mode (default)")
    parser.add_argument("--memory", action=argparse.BooleanOptionalAction, default=None,
                        help="enable or disable persistent local conversation memory")
    parser.add_argument("--debug-memory", action="store_true",
                        help="print retrieval counts and decisions without transcript text")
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
    print(f"Nova | Ollama | {settings.local_model} | /reset or /exit")
    print("Local memory enabled. /reset keeps saved exchanges." if session.memory is not None
          else "Session only. No persistent memory.")
    while True:
        try:
            text = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if text.lower() in {"exit", "quit", "/exit"}:
            break
        if text.lower() in {"reset", "/reset"}:
            session.reset()
            print("Session cleared.")
        elif text:
            reply = session.respond(text)
            print("Nova:" if reply.status == "success" else "Error:", reply.result)


if __name__ == "__main__":
    main()
