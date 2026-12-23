from .contracts import AgentResponse, Message
from .models import ModelError, ModelManager
from .settings import ROOT

PERSONA = ROOT / "agents" / "chat" / "persona_prompt_v2.txt"
GREETING = "At your service sir."


class ChatSession:
    def __init__(self, models: ModelManager, persona=PERSONA):
        self.models = models
        self.persona = persona.read_text(encoding="utf-8") if persona else ""
        self.reset()

    def reset(self) -> None:
        self.history: list[Message] = []
        if self.persona:
            self.history.append({"role": "system", "content": self.persona})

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
                status="error", result="Generation failed. Check Ollama and try /reset.",
                needs_followup=True,
            )
        self.history.extend([
            {"role": "user", "content": text},
            {"role": "assistant", "content": answer},
        ])
        return AgentResponse[str](status="success", result=answer, needs_followup=False)
