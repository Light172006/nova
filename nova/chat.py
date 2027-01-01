import logging
from datetime import datetime, timezone
from uuid import uuid4

from .context import build_prompt, calibrated_ratio, cost, recent_pairs
from .contracts import AgentResponse, Message
from .identity import question_key, stated_fact
from .models import ModelError, ModelManager
from .ollama import ReplyLimit
from .recall import (
    Statement,
    evidence_prompt,
    is_history_question,
    rank_statements,
    statements_in,
    strong_matches,
)
from .settings import ROOT
from .turn import Interrupted, answer_text, current

PERSONA = ROOT / "agents" / "chat" / "persona_prompt_v2.txt"
GREETING = "At your service sir."
logger = logging.getLogger(__name__)


def open_memory():
    try:
        from agents.chat.memory import ConversationalMemory

        return ConversationalMemory()
    except Exception:
        logger.warning(
            "Memory unavailable. Check requirements-memory.txt and storage access. Continuing without saving."
        )
        return None


class ChatSession:
    def __init__(self, models: ModelManager, persona=PERSONA):
        self.models = models
        self.persona = persona.read_text(encoding="utf-8") if persona else ""
        self.memory = open_memory() if models.settings.memory_enabled else None
        self.reset()

    def reset(self) -> None:
        self._ratio = 1.0
        self._facts: dict[str, str] = {}
        self._loaded_facts = False
        self._topic: Statement | None = None
        self._past: list[Statement] | None = None
        self._live: list[Statement] = []
        self.session_id = str(uuid4())
        self.history: list[Message] = []
        if self.persona:
            self.history.append({"role": "system", "content": self.persona})

    def _recall(self, text: str) -> list[str]:
        if self.memory is None:
            return []
        try:
            turns = self.memory.retrieve_relevant(
                text,
                top_k=self.models.settings.memory_top_k,
                max_distance=self.models.settings.memory_max_distance,
                exclude_session=self.session_id,
            )
            blocks = [
                block for turn in turns if (block := self.memory.format_context_block([turn]))
            ]
            logger.debug("[memory] chat vector_hits=%d usable=%d", len(turns), len(blocks))
            return blocks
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

    def _history_answer(self, text: str) -> tuple[str, Statement | None, bool]:
        settings = self.models.settings
        missing = "I couldn't verify that from your messages. Could you give me another detail?"
        try:
            if self._past is None:
                self._past = [
                    row for row in self.memory.user_statements() if row.session != self.session_id
                ]
            hits = self.memory.retrieve_relevant(
                text,
                top_k=settings.memory_top_k * 4,
                max_distance=settings.memory_max_distance,
                exclude_session=self.session_id,
            )
            candidates = rank_statements(
                text,
                self._past + self._live,
                {hit.entry_id: hit.distance for hit in hits},
                self._topic,
                settings.memory_top_k,
            )
        except Exception:
            logger.warning("Unable to check conversation evidence.")
            return "I couldn't access saved conversations to verify that.", None, True

        prompt, sources = evidence_prompt(
            text, self._topic, candidates, settings.context_tokens - 160
        )
        logger.debug(
            "[memory] history saved_statements=%d live_statements=%d vector_hits=%d "
            "candidates=%d in_budget=%d prior_topic=%s",
            len(self._past),
            len(self._live),
            len(hits),
            len(candidates),
            len(sources),
            self._topic is not None,
        )
        if not sources:
            return missing, None, True
        matches = strong_matches(text, sources)
        if len(matches) > 1 and self._topic is None:
            logger.debug("[memory] ambiguous matches=%d", len(matches))
            return (
                "I found multiple possible matches. Which one do you mean?\n"
                + "\n".join(f"• “{row.text}”" for row in matches[:2]),
                None,
                True,
            )
        choice = self.models.chat.select_source(prompt, len(sources))
        if type(choice) is not int or not 1 <= choice <= len(sources):
            logger.debug("[memory] no verified choice, strong_matches=%d", len(matches))
            if len(matches) == 1:
                return (
                    f"You mentioned “{matches[0].text}” Is that what you meant?",
                    matches[0],
                    True,
                )
            return missing, None, True
        logger.debug("[memory] selected source=%d", choice)
        source = sources[choice - 1]
        return f"You told me, “{source.text}”", source, False

    def respond(self, text: str, *, recalled: str = "") -> AgentResponse[str]:
        settings = self.models.settings
        try:
            if not text.strip():
                raise ModelError("Enter a message.")
            answer = self._direct_answer(text)
            if answer is not None:
                logger.debug("[memory] direct fact")
            topic = None
            followup = False
            if (
                answer is None
                and self.memory is not None
                and not recalled
                and not question_key(text)
                and is_history_question(text, self._topic is not None)
            ):
                answer, topic, followup = self._history_answer(text)
            blocks = []
            if answer is None:
                blocks = [recalled] if recalled else self._recall(text)
            prompt, raw = build_prompt(settings, self.history, text, blocks, self._ratio)
            if answer is None:
                turn = current.get()
                if turn and turn.on_generation:
                    turn.on_generation()
                token = answer_text.set(turn.on_text if turn else None)
                try:
                    answer = self.models.chat.generate(prompt).strip()
                finally:
                    answer_text.reset(token)
                if answer:
                    measured = getattr(self.models.chat, "last_prompt_tokens", None)
                    self._ratio = calibrated_ratio(prompt, measured)
            if not answer:
                raise ModelError("The model returned an empty reply. Try again.")
        except Interrupted:
            raise
        except ReplyLimit as exc:
            return AgentResponse[str](status="partial", result=str(exc), needs_followup=True)
        except ModelError as exc:
            return AgentResponse[str](status="error", result=str(exc), needs_followup=True)
        except Exception:
            return AgentResponse[str](
                status="error",
                result="Generation failed. Check Ollama and try /reset.",
                needs_followup=True,
            )

        # Commit only successful turns. Recall never enters either history.
        if turn := current.get():
            turn.commit()
        self._topic = topic
        if self.memory is not None:
            timestamp = datetime.now(timezone.utc).isoformat()
            self._live.extend(
                Statement(part, self.session_id, timestamp, "") for part in statements_in(text)
            )
        fact = stated_fact(text)
        if fact:
            key, value = fact
            self._facts[key] = value
        raw.append({"role": "assistant", "content": answer})
        system = raw[:1] if self.persona else []
        remaining = settings.context_tokens - sum(cost(m, self._ratio) for m in system)
        self.history = system + recent_pairs(raw[len(system) :], remaining, self._ratio)
        if self.memory is not None:
            try:
                saved = self.memory.store_turn(text, answer, session_id=self.session_id)
                logger.debug("[memory] saved=%s", bool(saved))
            except Exception:
                logger.warning("Exchange was not saved. Check local memory storage.")
        return AgentResponse[str](status="success", result=answer, needs_followup=followup)
