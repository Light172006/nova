"""Budget full exchanges without depending on a model-specific tokenizer."""
from .contracts import Message
from .models import ModelError
from .settings import Settings


def cost(message: Message) -> int:
    # Conservative byte estimate plus role and separator overhead. Ollama
    # applies its own model-specific template and enforces the actual window.
    return len(message["content"].encode("utf-8")) + 32


def recent_pairs(history: list[Message], budget: int) -> list[Message]:
    """Take the newest contiguous suffix of complete user/assistant pairs."""
    start = len(history)
    while start >= 2:
        budget -= cost(history[start - 2]) + cost(history[start - 1])
        if budget < 0:
            break
        start -= 2
    return history[start:]


def build_prompt(settings: Settings, history: list[Message], text: str,
                 memories: list[str]) -> tuple[list[Message], list[Message]]:
    system = history[:1] if history and history[0]["role"] == "system" else []
    user: Message = {"role": "user", "content": text}
    # Leave a margin for the model template in addition to the reply.
    available = settings.context_tokens - settings.max_new_tokens - 128
    room = available - sum(map(cost, system)) - cost(user)
    if room < 0:
        raise ModelError("Message and persona exceed the context budget. Shorten the message or increase context_tokens.")

    # Give recall at most half the remaining space. Skip oversized matches
    # individually so a shorter, lower-ranked exchange can still fit.
    recalled = []
    recall_room = room // 2
    for block in memories:
        size = len(block.encode("utf-8")) + 1
        if size <= recall_room:
            recalled.append(block)
            recall_room -= size
            room -= size
    recent = recent_pairs(history[len(system):], room)
    prompt: Message = {"role": "user", "content": "\n".join([*recalled, text])}
    return [*system, *recent, prompt], [*system, *recent, user]
