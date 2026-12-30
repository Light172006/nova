import argparse
import logging
import sys
from hashlib import sha256
from pathlib import Path

import yaml
from pydantic import ValidationError

from .authorization import Decision, Rejected
from .chat import PERSONA, ChatSession
from .models import ModelManager
from .orchestrator import DraftPreview, Orchestrator
from .orchestrator import reply as message
from .settings import DEFAULT_CONFIG, load_settings
from .voice_io import VoiceIO


def _config_stamp(path: Path) -> str:
    try:
        return sha256(path.read_bytes()).hexdigest()
    except FileNotFoundError:
        return "missing"


def main(persona: Path | None = PERSONA, *, voice_default: bool = False) -> None:
    parser = argparse.ArgumentParser(description="Nova assistant")
    parser.add_argument("--config", type=Path, help="YAML settings file")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--voice", action="store_true", help="speak replies and accept typed or recorded input"
    )
    mode.add_argument("--text", action="store_true", help="print replies without speaking")
    parser.add_argument("--voice-model", type=Path, help="path to a Piper .onnx voice")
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
        config = (args.config or DEFAULT_CONFIG).absolute()
        initial_stamp = _config_stamp(config)
        settings = load_settings(args.config)
        if args.memory is not None:
            settings = settings.model_copy(update={"memory_enabled": args.memory})
        session = ChatSession(ModelManager(settings), persona=persona)
    except ValidationError as exc:
        parser.error(str(exc.errors(include_input=False, include_url=False)))
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        parser.error(f"Cannot read config or persona ({type(exc).__name__}). Check paths and YAML.")

    def config_revision() -> str:
        try:
            current = _config_stamp(config)
        except OSError as exc:
            raise Rejected("Cannot verify settings. Check the configuration and restart Nova.") from exc
        if current != initial_stamp:
            raise Rejected("The config file changed. Restart Nova before approving local actions.")
        return current

    runtime = Orchestrator(
        session, progress=lambda status: print(f"Nova: {status}", flush=True),
        config_revision=config_revision,
    )
    speak = args.voice or (voice_default and not args.text)
    voice = VoiceIO(args.voice_model)
    if speak:
        print("Voice mode. Type /listen to record, or enter a message.")
    print(f"Nova | Ollama | {settings.local_model} | /help or /exit")
    print(
        f"Conversation memory: {'on (/reset keeps saved exchanges)' if session.memory is not None else 'off'}"
        f" | Activity: {'on' if settings.activity_enabled else 'off'}"
        f" | Profile: {'on' if settings.profile_enabled else 'off'}"
    )
    decisions = {"/confirm": Decision.APPROVE, "/deny": Decision.DENY, "/cancel": Decision.CANCEL}
    try:
        while True:
            review = runtime.authorization.pending
            try:
                text = input("You: ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            response_returned = False
            try:
                spoken = text.casefold() in {"/listen", "record"}
                if spoken:
                    runtime.cancel()
                    print("Listening for one message…")
                    transcript = voice.listen()
                    if not transcript:
                        continue
                    text = transcript.strip()
                    print(f"Heard: {text}")
                    if text.startswith("/"):
                        print("Type slash commands at the prompt.")
                        continue
                if text.casefold() in {"exit", "quit", "/exit"}:
                    break
                if text:
                    decision = decisions.get(text.casefold()) if not spoken else None
                    approving_draft = text.casefold() == "/confirm" and isinstance(runtime.pending, DraftPreview)
                    if review is not None and decision is not None:
                        if sys.stdin.isatty():
                            reply = runtime.decide_local(review, decision)
                        else:
                            runtime.cancel()
                            reply = message("Use an interactive terminal to decide on this local action.", error=True)
                    else:
                        reply = runtime.respond(text)
                    label = {"success": "Nova", "partial": "Nova (partial)", "error": "Error"}
                    print(f"{label[reply.status]}:", reply.result, flush=True)
                    response_returned = True
                    if speak and reply.status != "error" and text.casefold() != "/help":
                        if runtime.authorization.pending is not None:
                            voice.say("Local action ready. Review the details in the terminal.")
                        elif isinstance(runtime.pending, DraftPreview) and len(reply.result) > 400:
                            voice.say("Draft ready. Review it in the terminal before confirming.")
                        elif approving_draft and len(reply.result) > 400:
                            voice.say("Draft approved and ready to copy.")
                        else:
                            voice.say(reply.result)
            except KeyboardInterrupt:
                runtime.cancel()
                if response_returned:
                    print("Output interrupted. The result is shown above.", flush=True)
                elif text.casefold() == "/confirm":
                    print("Confirmation interrupted. Outcome unknown. Check before retrying.", flush=True)
                else:
                    print("Interrupted.", flush=True)
    finally:
        runtime.close()


if __name__ == "__main__":
    main()
