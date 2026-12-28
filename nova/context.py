"""Budget full exchanges without depending on a model-specific tokenizer."""
import math
import re

from .contracts import Message
from .models import ModelError
from .settings import Settings


def calibrated_ratio(prompt: list[Message], tokens: int | None) -> float:
    """Use only completed, nontrivial Ollama samples. Keep 25% headroom."""
    if type(tokens) is not int or tokens <= 0:
        return 1.0
    size = sum(len(m["content"].encode("utf-8")) for m in prompt)
    return max(1.0, min(2.0, size / (tokens * 1.25))) if size >= 256 else 1.0


def text_cost(text: str, ratio: float) -> int:
    # Discount only ordinary words. Reserve full bytes for numbers, punctuation,
    # Unicode and long identifiers even after observing a compressible prompt.
    size = len(text.encode("utf-8"))
    if ratio <= 1:
        return size
    prose = sum(len(word) for word in re.findall(r"\b[A-Za-z]{3,12}\b", text))
    return size - prose + math.ceil(prose / ratio)


def cost(message: Message, ratio: float = 1.0) -> int:
    return text_cost(message["content"], ratio) + 32


def recent_pairs(history: list[Message], budget: int, ratio: float = 1.0) -> list[Message]:
    """Take the newest contiguous suffix of complete user/assistant pairs."""
    start = len(history)
    while start >= 2:
        budget -= cost(history[start - 2], ratio) + cost(history[start - 1], ratio)
        if budget < 0:
            break
        start -= 2
    return history[start:]


def build_prompt(settings: Settings, history: list[Message], text: str,
                 memories: list[str], ratio: float = 1.0) -> tuple[list[Message], list[Message]]:
    system = history[:1] if history and history[0]["role"] == "system" else []
    user: Message = {"role": "user", "content": text}
    # Leave a margin for the model template in addition to the reply.
    available = settings.context_tokens - settings.max_new_tokens - 128
    room = available - sum(cost(m, ratio) for m in system) - cost(user, ratio)
    if room < 0:
        raise ModelError("Message and persona exceed the context budget. Shorten the message or increase context_tokens.")

    # Give recall at most half the remaining space. Skip oversized matches
    # individually so a shorter, lower-ranked exchange can still fit.
    recalled = []
    recall_room = room // 2
    for block in memories:
        size = text_cost(block, ratio) + 1
        if size <= recall_room:
            recalled.append(block)
            recall_room -= size
            room -= size
    recent = recent_pairs(history[len(system):], room, ratio)
    prompt: Message = {"role": "user", "content": "\n".join([*recalled, text])}
    return [*system, *recent, prompt], [*system, *recent, user]
