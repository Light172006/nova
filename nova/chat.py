from .contracts import AgentResponse, Message
from .models import ModelError, ModelManager
from .settings import ROOT

PERSONA = ROOT / "agents" / "chat" / "persona_prompt_v2.txt"
GREETING = "At your service sir."


class ChatSession:
    def __init__(self, models: ModelManager):
        self.models = models
        self.persona = PERSONA.read_text(encoding="utf-8")
        self.reset()

    def reset(self) -> None:
        # Gemma's template expects alternating user and assistant turns.
        self.history: list[Message] = [
            {"role": "user", "content": self.persona},
            {"role": "assistant", "content": GREETING},
        ]

    def respond(self, text: str, *, recalled: str = "") -> AgentResponse[str]:
        prompt: Message = {"role": "user", "content": f"{recalled}\n{text}" if recalled else text}
        try:
            answer = self.models.chat.generate([*self.history, prompt]).strip()
            if not answer:
                raise ModelError("The model returned an empty reply. Try again.")
        except ModelError as exc:
            return AgentResponse[str](status="error", result=str(exc), needs_followup=True)
        except Exception:
            return AgentResponse[str](
                status="error", result="Generation failed. Try /reset and check GPU memory.",
                needs_followup=True,
            )
        self.history.extend([
            {"role": "user", "content": text},
            {"role": "assistant", "content": answer},
        ])
        return AgentResponse[str](status="success", result=answer, needs_followup=False)
