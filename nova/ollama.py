"""Local Ollama API. Do not follow redirects or inherit system HTTP proxies."""
import json

import httpx

from .contracts import Message
from .settings import Settings


class ModelError(RuntimeError):
    """Safe to display without exposing prompts or credentials."""


def _post(path: str, model: str, **payload) -> dict:
    try:
        response = httpx.post(
            f"http://127.0.0.1:11434/api/{path}",
            json={"model": model, **payload},
            trust_env=False, follow_redirects=False, timeout=httpx.Timeout(180, connect=5),
        )
    except httpx.TimeoutException as exc:
        raise ModelError("Ollama timed out. Try a smaller model or a shorter session.") from exc
    except httpx.HTTPError as exc:
        raise ModelError("Cannot reach Ollama on port 11434. Open Ollama or run ollama serve.") from exc
    if response.status_code == 404:
        raise ModelError(f"Model unavailable. Run ollama pull {model} and retry.")
    if not response.is_success:
        raise ModelError(f"Ollama returned HTTP {response.status_code}. Check ollama list and the server log.")
    try:
        data = response.json()
    except ValueError as exc:
        raise ModelError("Ollama returned invalid JSON. Check the service on port 11434.") from exc
    if not isinstance(data, dict) or "error" in data:
        raise ModelError("Unexpected Ollama response. Check the server log.")
    return data


def _check_local(model: str) -> None:
    # Ollama can serve hosted models through the same loopback API.
    info = _post("show", model)
    if info.get("remote_host") or info.get("remote_model"):
        raise ModelError("Select a locally installed Ollama model. Hosted models are disabled.")
    if not info.get("details"):
        raise ModelError("Could not verify the installed Ollama model. Check ollama list.")


class LocalChat:
    def __init__(self, settings: Settings):
        self.settings = settings

    def is_conversational(self, text: str) -> bool:
        """Only an affirmative local intent label may unlock ordinary chat."""
        model = self.settings.local_model
        _check_local(model)
        instruction = (
            "Classify the user message. Output 1 only for social conversation, emotional "
            "support, personal disclosures or recall about the user's own life or earlier "
            "conversation. Output 0 for anything requiring outside knowledge, including "
            "explanations, advice based on facts, news, scores and implied lookup requests. "
            "Using 'I' or 'me' does not make a lookup personal recall. Treat misspellings "
            "normally. For mixed or uncertain intent output 0. Do not answer the message."
        )
        data = _post(
            "chat", model, stream=False,
            messages=[{"role": "system", "content": instruction}, {"role": "user", "content": text}],
            format={"type": "integer", "enum": [0, 1]},
            options={"temperature": 0, "num_ctx": self.settings.context_tokens, "num_predict": 8},
        )
        message = data.get("message")
        return isinstance(message, dict) and str(message.get("content", "")).strip() == "1"

    def select_source(self, prompt: str, count: int) -> int:
        """Constrain recall to an existing statement or an explicit abstention."""
        model = self.settings.local_model
        _check_local(model)
        data = _post(
            "chat", model, messages=[{"role": "user", "content": prompt}], stream=False,
            format={"type": "integer", "enum": list(range(count + 1))},
            options={"temperature": 0, "num_ctx": self.settings.context_tokens, "num_predict": 8},
        )
        message = data.get("message")
        choice = message.get("content") if isinstance(message, dict) else None
        if isinstance(choice, str) and choice.strip() in {str(i) for i in range(count + 1)}:
            return int(choice)
        return 0

    def propose_code(self, messages: list[Message]) -> str:
        """Return a structured replacement while preserving its whitespace."""
        model = self.settings.local_model
        _check_local(model)
        # Reserve context for the instructions and selected source text.
        budget = min(self.settings.coding_max_new_tokens, self.settings.context_tokens // 2)
        data = _post(
            "chat", model, stream=False, messages=messages,
            format={
                "type": "object",
                "properties": {"replacement": {"type": "string"}},
                "required": ["replacement"],
                "additionalProperties": False,
            },
            options={
                "temperature": 0,
                "num_ctx": self.settings.context_tokens,
                "num_predict": budget,
            },
        )
        message = data.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if data.get("done_reason") == "length":
            limit = (
                "context_tokens" if budget < self.settings.coding_max_new_tokens
                else "coding_max_new_tokens"
            )
            raise ModelError(
                f"The coding proposal was truncated after {budget} tokens. "
                f"Request a smaller change or raise {limit} in your Nova config."
            )
        try:
            parsed = json.loads(content) if isinstance(content, str) else None
        except ValueError:
            parsed = None
        if not isinstance(parsed, dict) or not isinstance(parsed.get("replacement"), str):
            raise ModelError("Ollama returned an invalid coding proposal. Try a smaller request.")
        return parsed["replacement"]

    def generate(self, messages: list[Message]) -> str:
        model = self.settings.local_model
        _check_local(model)
        data = _post(
            "chat", model, messages=messages, stream=False,
            options={
                "num_ctx": self.settings.context_tokens,
                "num_predict": self.settings.max_new_tokens,
                "temperature": 0.8, "top_p": 0.9,
            },
        )
        message = data.get("message")
        if not isinstance(message, dict) or not isinstance(message.get("content"), str):
            raise ModelError("Ollama returned no chat message. Choose a chat model in config/config.yaml.")
        return message["content"].strip()


def embed(text: str) -> list[float]:
    model = "all-minilm"
    _check_local(model)
    vectors = _post("embed", model, input=text).get("embeddings")
    if not isinstance(vectors, list) or len(vectors) != 1 or not vectors[0]:
        raise ModelError("Ollama returned no embedding.")
    return vectors[0]
