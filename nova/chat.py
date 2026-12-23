import logging
from uuid import uuid4

from .context import build_prompt, cost, recent_pairs
from .contracts import AgentResponse, Message
from .identity import question_key, stated_fact
from .models import ModelError, ModelManager
from .settings import ROOT

PERSONA = ROOT / "agents" / "chat" / "persona_prompt_v2.txt"
GREETING = "At your service sir."
logger = logging.getLogger(__name__)


def open_memory():
    try:
        from agents.chat.memory import ConversationalMemory
        return ConversationalMemory()
    except Exception:
        logger.warning("Memory unavailable. Check requirements-memory.txt and storage access. Continuing without saving.")
        return None


class ChatSession:
    def __init__(self, models: ModelManager, persona=PERSONA):
        self.models = models
        self.persona = persona.read_text(encoding="utf-8") if persona else ""
        self.memory = open_memory() if models.settings.memory_enabled else None
        self.reset()

    def reset(self) -> None:
        self._facts: dict[str, str] = {}
        self._loaded_facts = False
        self.session_id = str(uuid4())
        self.history: list[Message] = []
        if self.persona:
            self.history.append({"role": "system", "content": self.persona})

    def _recall(self, text: str) -> list[str]:
        if self.memory is None:
            return []
        try:
            turns = self.memory.retrieve_relevant(
                text, top_k=self.models.settings.memory_top_k,
                max_distance=self.models.settings.memory_max_distance,
                exclude_session=self.session_id,
            )
            return [self.memory.format_context_block([turn]) for turn in turns]
        except Exception:
            logger.warning("Recall unavailable. Continuing with session history.")
            return []

    @property
    def user_name(self) -> str | None:
        return self._facts.get("name")

    def _direct_answer(self, text: str) -> str | None:
        key = question_key(text)
        if not key:
            return None
        if key not in self._facts and self.memory is not None and not self._loaded_facts:
            try:
                # A new statement in this session wins even if its write failed.
                self._facts = self.memory.user_facts() | self._facts
                self._loaded_facts = True
            except Exception:
                logger.warning("Could not read saved user facts.")
        value = self._facts.get(key)
        return f"Your {key} is {value}." if value else None

    def respond(self, text: str, *, recalled: str = "") -> AgentResponse[str]:
        settings = self.models.settings
        try:
            if not text.strip():
                raise ModelError("Enter a message.")
            answer = self._direct_answer(text)
            blocks = []
            if answer is None:
                blocks = [recalled] if recalled else self._recall(text)
            prompt, raw = build_prompt(settings, self.history, text, blocks)
            if answer is None:
                answer = self.models.chat.generate(prompt).strip()
            if not answer:
                raise ModelError("The model returned an empty reply. Try again.")
        except ModelError as exc:
            return AgentResponse[str](status="error", result=str(exc), needs_followup=True)
        except Exception:
            return AgentResponse[str](
                status="error", result="Generation failed. Check Ollama and try /reset.",
                needs_followup=True,
            )

        # Commit only successful turns. Recall never enters either history.
        fact = stated_fact(text)
        if fact:
            key, value = fact
            self._facts[key] = value
        raw.append({"role": "assistant", "content": answer})
        system = raw[:1] if self.persona else []
        remaining = settings.context_tokens - sum(map(cost, system))
        self.history = system + recent_pairs(raw[len(system):], remaining)
        if self.memory is not None:
            try:
                self.memory.store_turn(text, answer, session_id=self.session_id)
            except Exception:
                logger.warning("Exchange was not saved. Check local memory storage.")
        return AgentResponse[str](status="success", result=answer, needs_followup=False)
