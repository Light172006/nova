"""Local Ollama API. Do not follow redirects or inherit system HTTP proxies."""
import json
import os
import ssl
from collections.abc import Callable
from contextlib import closing, suppress
from contextvars import ContextVar, copy_context
from functools import lru_cache
from queue import Empty, Queue
from threading import Event, Thread, current_thread, main_thread
from typing import TypeVar

import certifi
import httpx

from .contracts import Message
from .settings import Settings
from .turn import Interrupted, answer_text, checkpoint, current


class ModelError(RuntimeError):
    """Safe to display without exposing prompts or credentials."""


class ReplyLimit(Exception):
    """The model returned visible text and stopped at its generation limit."""


T = TypeVar("T")

_owned_endpoint: ContextVar[Callable[[], str] | None] = ContextVar("owned_ollama", default=None)


def endpoint_url() -> str:
    """Resolve the scoped desktop endpoint, or the existing CLI loopback default."""
    checkpoint()
    owned = _owned_endpoint.get()
    return owned() if owned is not None else "http://127.0.0.1:11434"


@lru_cache(maxsize=1)
def _local_tls_context() -> ssl.SSLContext:
    """Reuse HTTPX's verifying CA context for the fixed local-only client.

    HTTPX otherwise reloads the CA bundle for every new client, even for the
    plain HTTP loopback endpoint. Connections and interrupt cleanup still use
    their original per-request clients; only the immutable TLS configuration
    is reused. This matches HTTPX's default with trust_env=False.
    """
    return ssl.create_default_context(cafile=certifi.where())


def _new_local_client() -> httpx.Client:
    return httpx.Client(
        trust_env=False, follow_redirects=False, timeout=httpx.Timeout(180, connect=5),
        verify=_local_tls_context(),
    )


def _close_local_client(client: httpx.Client) -> None:
    with suppress(OSError, httpx.HTTPError):
        client.close()


def _interruptible(operation: Callable[[], T], *, abort=None) -> T:
    # A blocked socket read on Windows can defer Ctrl+C. The caller owns and
    # closes the request client when this interruptible wait ends.
    results: Queue[T | Exception] = Queue(maxsize=1)
    stopped = Event()

    def request():
        try:
            checkpoint()
            result = operation()
            results.put(result)
        except Exception as exc:
            results.put(exc)
        finally:
            stopped.set()

    context = copy_context()
    Thread(target=context.run, args=(request,), daemon=True).start()
    while True:
        try:
            checkpoint()
            result = results.get(timeout=0.05)
        except Interrupted:
            if abort is not None:
                abort()
                # The desktop stays busy until the request thread has exited.
                stopped.wait()
            raise
        except Empty:
            if stopped.is_set() and results.empty():
                raise ModelError("Ollama request ended without a result.")
            continue
        if isinstance(result, Exception):
            raise result
        return result


def _windows_request(operation: Callable[[httpx.Client], T]) -> T:
    client = _new_local_client()
    try:
        return _interruptible(lambda: operation(client))
    finally:
        _close_local_client(client)


def _post(path: str, model: str, *, _client: httpx.Client | None = None, **payload) -> dict:
    url = f"{endpoint_url()}/api/{path}"
    body = {"model": model, **payload}
    try:
        if _client is not None:
            response = _client.post(url, json=body, follow_redirects=False)
        elif current.get() is not None or (os.name == "nt" and current_thread() is main_thread()):
            response = _windows_request(lambda client: client.post(url, json=body))
        else:
            response = httpx.post(
                url, json=body,
                trust_env=False, follow_redirects=False, timeout=httpx.Timeout(180, connect=5),
                verify=_local_tls_context(),
            )
    except httpx.TimeoutException as exc:
        raise ModelError("Ollama timed out. Try a smaller model or a shorter session.") from exc
    except httpx.HTTPError as exc:
        if _owned_endpoint.get() is None:
            raise ModelError("Cannot reach Ollama on port 11434. Open Ollama or run ollama serve.") from exc
        raise ModelError("Cannot reach the selected local Ollama server.") from exc
    if response.status_code == 404:
        if _owned_endpoint.get() is None:
            raise ModelError(f"Model unavailable. Run ollama pull {model} and retry.")
        raise ModelError("The selected model is unavailable on the local Ollama server.")
    if not response.is_success:
        raise ModelError(f"Ollama returned HTTP {response.status_code}. Check ollama list and the server log.")
    try:
        data = response.json()
    except ValueError as exc:
        raise ModelError("The local Ollama server returned invalid JSON.") from exc
    if not isinstance(data, dict) or "error" in data:
        raise ModelError("Unexpected Ollama response. Check the server log.")
    return data


def _check_local(model: str, *, client: httpx.Client | None = None) -> dict:
    # Ollama can serve hosted models through the same loopback API.
    info = _post("show", model, _client=client)
    if info.get("remote_host") or info.get("remote_model"):
        raise ModelError("Select a locally installed Ollama model. Hosted models are disabled.")
    if not info.get("details"):
        raise ModelError("Could not verify the installed Ollama model. Check ollama list.")
    return info


def thinking_options(info: dict) -> dict:
    """Ask models advertising thinking to answer directly."""
    thinking = info.get("thinking")
    if isinstance(thinking, dict) and isinstance(values := thinking.get("values"), list):
        return {"think": False} if any(value is not False for value in values) else {}
    return {"think": False} if "thinking" in (info.get("capabilities") or []) else {}


def _chat_chunks(model: str, *, client: httpx.Client | None = None, **payload):
    options = {"json": {"model": model, "stream": True, **payload}}
    url = f"{endpoint_url()}/api/chat"
    if client is None:
        stream = httpx.stream(
            "POST", url, **options,
            trust_env=False, follow_redirects=False, timeout=httpx.Timeout(180, connect=5),
            verify=_local_tls_context(),
        )
    else:
        stream = client.stream("POST", url, **options, follow_redirects=False)
    try:
        with stream as response:
            if not response.is_success:
                raise ModelError(f"Ollama returned HTTP {response.status_code}. Check ollama list and the server log.")
            for line in response.iter_lines():
                checkpoint()
                if not line:
                    continue
                chunk = json.loads(line)
                if not isinstance(chunk, dict) or "error" in chunk:
                    raise ModelError("Unexpected Ollama response. Check the server log.")
                yield chunk
                if chunk.get("done") is True:
                    return
            raise ModelError("Ollama closed the stream before completing the reply.")
    except httpx.TimeoutException as exc:
        raise ModelError("Ollama timed out. Try a smaller model or a shorter session.") from exc
    except httpx.HTTPError as exc:
        raise ModelError("Lost the connection to Ollama during generation.") from exc
    except ValueError as exc:
        raise ModelError("The local Ollama server returned invalid JSON.") from exc


class LocalChat:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.last_prompt_tokens: int | None = None

    def is_conversational(self, text: str) -> bool:
        """Only an affirmative local intent label may unlock ordinary chat."""
        model = self.settings.local_model
        think = thinking_options(_check_local(model))
        instruction = (
            "Classify the user message. Output 1 only for social conversation, emotional "
            "support, personal disclosures or recall about the user's own life or earlier "
            "conversation. Output 0 for anything requiring outside knowledge, including "
            "explanations, advice based on facts, news, scores and implied lookup requests. "
            "Using 'I' or 'me' does not make a lookup personal recall. Treat misspellings "
            "normally. For mixed or uncertain intent output 0. Do not answer the message."
        )
        data = _post(
            "chat", model, **think, stream=False,
            messages=[{"role": "system", "content": instruction}, {"role": "user", "content": text}],
            format={"type": "integer", "enum": [0, 1]},
            options={"temperature": 0, "num_ctx": self.settings.context_tokens, "num_predict": 8},
        )
        message = data.get("message")
        return isinstance(message, dict) and str(message.get("content", "")).strip() == "1"

    def select_source(self, prompt: str, count: int) -> int:
        """Constrain recall to an existing statement or an explicit abstention."""
        model = self.settings.local_model
        think = thinking_options(_check_local(model))
        data = _post(
            "chat", model, **think, messages=[{"role": "user", "content": prompt}], stream=False,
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
        think = thinking_options(_check_local(model))
        # Reserve context for the instructions and selected source text.
        budget = min(self.settings.coding_max_new_tokens, self.settings.context_tokens // 2)
        data = _post(
            "chat", model, **think, stream=False, messages=messages,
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

    def stream_generation(self, messages: list[Message], *, client: httpx.Client | None = None):
        if client is not None:
            # A supplied client is caller-controlled, so keep the model check
            # on the separately constructed local-only client.
            model = self.settings.local_model
            think = thinking_options(_check_local(model))
            return _chat_chunks(model, client=client, messages=messages, **think,
                                options=self._generation_options())
        return self._stream_with_local_client(messages, client=None)

    def _generation_options(self):
        return {
            "num_ctx": self.settings.context_tokens,
            "num_predict": self.settings.max_new_tokens,
            "temperature": 0.8, "top_p": 0.9,
        }

    def _stream_with_local_client(self, messages: list[Message], *, client: httpx.Client | None):
        model = self.settings.local_model
        options = self._generation_options()

        def chunks():
            owned = client is None
            local_client = _new_local_client() if owned else client
            try:
                check = lambda: _check_local(model, client=local_client)
                info = _interruptible(check) if os.name == "nt" and current_thread() is main_thread() else check()
                with closing(_chat_chunks(model, client=local_client, messages=messages,
                                          **thinking_options(info), options=options)) as source:
                    yield from source
            finally:
                if owned:
                    _close_local_client(local_client)

        return chunks()

    def generate(self, messages: list[Message]) -> str:
        if answer_text.get() is not None:
            client = _new_local_client()
            try:
                return _interruptible(
                    lambda: self._collect_reply(messages, client=client, _local_client=True),
                    abort=lambda: _close_local_client(client),
                )
            finally:
                _close_local_client(client)
        if os.name == "nt":
            return self._generate_windows(messages)
        return self._collect_reply(messages)

    def _generate_windows(self, messages: list[Message]) -> str:
        return _windows_request(lambda client: self._collect_reply(messages, client=client, _local_client=True))

    def _collect_reply(self, messages: list[Message], *, client: httpx.Client | None = None,
                       _local_client: bool = False) -> str:
        parts = []
        publish = answer_text.get()
        limited = False
        stream = (self._stream_with_local_client(messages, client=client) if _local_client
                  else self.stream_generation(messages, client=client))
        with closing(stream) as chunks:
            for chunk in chunks:
                if chunk.get("done") is True:
                    self.last_prompt_tokens = chunk.get("prompt_eval_count")
                    limited = chunk.get("done_reason") == "length"
                message = chunk.get("message")
                content = message.get("content") if isinstance(message, dict) else None
                if isinstance(content, str) and content:
                    if publish is not None:
                        publish(content)
                    parts.append(content)
        if not parts:
            raise ModelError("Ollama returned no chat message. Choose a chat model in config/config.yaml.")
        answer = "".join(parts).strip()
        if publish is not None and limited and answer:
            raise ReplyLimit(answer)
        return answer


def embed(text: str) -> list[float]:
    model = "all-minilm"
    _check_local(model)
    vectors = _post("embed", model, input=text).get("embeddings")
    if not isinstance(vectors, list) or len(vectors) != 1 or not vectors[0]:
        raise ModelError("Ollama returned no embedding.")
    return vectors[0]
