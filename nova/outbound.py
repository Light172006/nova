"""Per-request disclosure review at the synchronous HTTP transport boundary."""

import ipaddress
import json
import os
import re
import socket
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from threading import Lock
from time import monotonic
from typing import Literal
from urllib.parse import parse_qsl, unquote

import httpx

from .authorization import (
    Authorization,
    Decision,
    ExecutionFailed,
    Invocation,
    Operation,
    Rejected,
    Review,
    Revision,
    StepPreview,
    _Permit,
    require_permit,
    review_text,
)
from .settings import Settings

Provider = Literal["gemini", "tavily", "wikipedia", "page"]
ReviewDisclosure = Callable[[Review], Decision]
ResearchPurpose = Literal["Research", "Draft research"]

GEMINI = "https://generativelanguage.googleapis.com"
TAVILY = "https://api.tavily.com"
WIKIPEDIA = "https://en.wikipedia.org/w/api.php"
_PROVIDERS = {
    "gemini": "Gemini",
    "tavily": "Tavily",
    "wikipedia": "Wikipedia",
    "page": "Public website",
}
_KEYS = {"gemini": "GEMINI_API_KEY", "tavily": "TAVILY_API_KEY"}
_SENSITIVE_NAME = re.compile(
    r"(?i)authorization|cookie|credential|password|secret|token|api[_-]?key|^key$|"
    r"^sig(?:nature)?$|^x-amz-|^x-goog-"
)
_SENSITIVE_JSON_FIELD = re.compile(
    r"(?i)^(?:authorization|cookies?|credentials?|password|secret|(?:access[_-]?|auth[_-]?)token|"
    r"api[_-]?key|private[_-]?key)$"
)
_MAX_REQUEST_BYTES = 256 * 1024
_MAX_RESPONSE_BYTES = 2 * 1024 * 1024


def _checked_json(value: object) -> None:
    if isinstance(value, str):
        review_text(value, multiline=True)
    elif isinstance(value, dict):
        for key, child in value.items():
            if _SENSITIVE_JSON_FIELD.search(key):
                raise Rejected("The disclosure contains a sensitive field.")
            _checked_json(key)
            _checked_json(child)
    elif isinstance(value, list):
        for child in value:
            _checked_json(child)


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise Rejected("The disclosure has ambiguous JSON fields.")
    return result


def _gemini_preview(payload: dict) -> str:
    # Gemini 3 function-call signatures are opaque provider protocol data. Plaintext
    # thoughts, media, server-side tools and file/cached-content references are blocked.
    if payload.keys() - {
        "contents",
        "systemInstruction",
        "tools",
        "toolConfig",
        "generationConfig",
        "safetySettings",
    }:
        raise Rejected("Unsupported Gemini request fields.")
    for tool in payload.get("tools", []):
        if set(tool) != {"functionDeclarations"}:
            raise Rejected("Unsupported hosted Gemini tool.")
    contents = list(payload["contents"])
    if "systemInstruction" in payload:
        contents.append(payload["systemInstruction"])
    for message in contents:
        if message.keys() - {"role", "parts"}:
            raise Rejected("Unsupported Gemini message fields.")
        for part in message["parts"]:
            if part.keys() - {
                "text",
                "functionCall",
                "functionResponse",
                "thoughtSignature",
            }:
                raise Rejected(
                    "The hosted request contains unsupported or private model content."
                )
            if "thoughtSignature" in part:
                signature = part["thoughtSignature"]
                if not isinstance(signature, str) or not re.fullmatch(
                    r"[A-Za-z0-9+/=_-]+", signature
                ):
                    raise Rejected("Unsupported Gemini continuation metadata.")
                part["thoughtSignature"] = "[opaque Gemini continuation metadata]"
    return json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False)


@dataclass(frozen=True)
class Disclosure:
    provider: Provider
    purpose: str
    method: str
    url: str = field(repr=False)
    body: bytes = field(repr=False)

    def preview(self, settings: Settings) -> StepPreview:
        url = httpx.URL(self.url)
        if (
            str(url) != self.url
            or url.scheme not in {"http", "https"}
            or not url.host
            or url.userinfo
            or url.fragment
            or len(self.url) > 8192
        ):
            raise Rejected("Unsupported disclosure destination.")
        review_text(unquote(self.url, errors="strict"))
        parameters = parse_qsl(
            url.query.decode("ascii"), errors="strict", max_num_fields=128
        )
        for key, _ in parameters:
            if _SENSITIVE_NAME.search(key):
                raise Rejected("The destination contains sensitive URL parameters.")
        endpoints = {
            "gemini": f"{GEMINI}/v1beta/models/{settings.gemini_model}:generateContent",
            "tavily": f"{TAVILY}/search",
            "wikipedia": WIKIPEDIA,
        }
        if (
            self.provider in endpoints
            and str(url.copy_with(query=None)) != endpoints[self.provider]
        ):
            raise Rejected("The destination is outside the provider allowlist.")
        if self.provider in {"gemini", "tavily"}:
            if (
                self.method != "POST"
                or url.query
                or not 0 < len(self.body) <= _MAX_REQUEST_BYTES
            ):
                raise Rejected("Unsupported outbound request.")
            data = json.loads(
                self.body.decode("utf-8"), object_pairs_hook=_unique_object
            )
            if not isinstance(data, dict):
                raise Rejected("Unsupported outbound JSON payload.")
            _checked_json(data)
            content = (
                _gemini_preview(data)
                if self.provider == "gemini"
                else json.dumps(
                    data,
                    ensure_ascii=False,
                    indent=2,
                    allow_nan=False,
                )
            )
        else:
            if self.method != "GET" or self.body:
                raise Rejected("Only read-only page requests are supported.")
            content = json.dumps(parameters, ensure_ascii=False) if parameters else ""
        return StepPreview(
            f"Provider = {_PROVIDERS[self.provider]}",
            "This review permits one request. Further disclosures require separate review.",
            details=(
                ("Purpose", self.purpose),
                ("Destination", self.url),
                ("HTTP operation", self.method),
                (
                    "Included context",
                    "Only the content below and destination above. No automatic "
                    "profile, memory, local files or unrelated conversation history.",
                ),
            ),
            diff=content,
        )


class Outbound:
    """Binds a live workflow to the existing authorization session and turn."""

    def __init__(
        self,
        authorization: Authorization,
        turn: int,
        revision: Revision,
        settings: Callable[[], Settings],
        review: ReviewDisclosure | None,
        purpose: ResearchPurpose = "Research",
    ):
        self._authorization = authorization
        self._turn = turn
        self._revision = revision
        self._settings = settings
        self._review = review
        self._purpose = purpose

    @contextmanager
    def activate(self) -> Iterator[None]:
        token = _flow.set(self)
        try:
            yield
        finally:
            _flow.reset(token)

    def check(self) -> None:
        self._authorization.check_turn(self._turn, self._revision)
        self._check_permissions()
        if self._review is None:
            raise Rejected(
                "Use an interactive terminal to review this outbound disclosure."
            )

    def _check_permissions(self) -> None:
        settings = self._settings()
        if not (settings.allow_web and settings.allow_cloud):
            raise Rejected("Outbound research requires both allow_web and allow_cloud.")

    @contextmanager
    def request(self, provider: Provider, purpose: str) -> Iterator[None]:
        self.check()
        token = _attempt.set(_Attempt(self, provider, f"{self._purpose} · {purpose}"))
        try:
            yield
        finally:
            _attempt.reset(token)

    def _send(self, disclosure: Disclosure, request: httpx.Request) -> httpx.Response:
        self.check()
        assert self._review is not None
        try:
            preview = disclosure.preview(self._settings())
        except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
            raise Rejected("The outbound request cannot be safely reviewed.") from None
        key_name = _KEYS.get(disclosure.provider)
        key = os.getenv(key_name, "").strip() if key_name else ""
        if key_name and not re.fullmatch(r"[!-~]+", key):
            raise Rejected(
                "The configured provider credential is unavailable or invalid."
            )

        def revalidate() -> None:
            self._check_permissions()
            if key_name and os.getenv(key_name, "").strip() != key:
                raise Rejected(
                    "The provider settings changed. Request a fresh preview."
                )
            if (request.method, str(request.url), request.content) != (
                disclosure.method,
                disclosure.url,
                disclosure.body,
            ):
                raise Rejected("The request changed. Request a fresh preview.")

        response = None

        def execute(approved: Disclosure, *, permit: _Permit) -> str:
            nonlocal response
            require_permit(permit, execute, approved)
            headers = {
                "User-Agent": "NovaBot/0.1 (personal assistant; read-only)",
                "Accept-Encoding": "identity",
            }
            timeout = 30.0 if approved.provider == "gemini" else 10.0
            if approved.body:
                headers["Content-Type"] = "application/json"
            if key_name:
                if approved.provider == "gemini":
                    headers["x-goog-api-key"] = key
                else:
                    headers["Authorization"] = f"Bearer {key}"

            url = httpx.URL(approved.url)
            extensions: dict = {
                "timeout": dict.fromkeys(("connect", "read", "write", "pool"), timeout)
            }
            dns_started = False

            def begin_dns() -> None:
                nonlocal dns_started
                permit.dispatch()
                dns_started = True

            if approved.provider == "page":
                # Resolve only after approval and use that public address for the
                # connection. Keep the original authority for Host and TLS checks.
                ip = _public_address(url, begin_dns)
                headers["Host"] = url.netloc.decode("ascii")
                extensions["sni_hostname"] = url.raw_host.decode("ascii")
                url = url.copy_with(host=str(ip))
            with _http_transport() as transport:
                request = httpx.Request(
                    approved.method,
                    url,
                    headers=headers,
                    content=approved.body,
                    extensions=extensions,
                )
                if dns_started:
                    revalidate()
                    permit.checkpoint()
                else:
                    permit.dispatch()
                deadline = monotonic() + timeout
                with closing(transport.handle_request(request)) as received:
                    if monotonic() >= deadline:
                        raise TimeoutError
                    if received.is_redirect and approved.provider != "page":
                        raise ExecutionFailed("Provider redirects are blocked.")
                    body = bytearray()
                    if received.status_code < 400 and not received.is_redirect:
                        for chunk in received.iter_bytes():
                            if monotonic() >= deadline:
                                raise TimeoutError
                            remaining = _MAX_RESPONSE_BYTES - len(body)
                            if len(chunk) > remaining and approved.provider != "page":
                                raise ExecutionFailed(
                                    "The provider response exceeded the size limit."
                                )
                            body.extend(chunk[:remaining])
                            self._authorization.check_turn(self._turn, self._revision)
                            if remaining <= len(chunk) and approved.provider == "page":
                                break
                    response_headers = {
                        name: received.headers[name]
                        for name in ("content-type", "location")
                        if name in received.headers
                    }
                    response = httpx.Response(
                        received.status_code,
                        headers=response_headers,
                        content=bytes(body),
                        request=httpx.Request(approved.method, approved.url),
                    )
                    if received.status_code >= 400:
                        raise ExecutionFailed(
                            f"{_PROVIDERS[approved.provider]} returned HTTP {received.status_code}."
                        )
            return "Provider request completed."

        review = self._authorization.prepare(
            self._turn,
            Operation(
                "outbound",
                disclosure.provider,
                (Invocation(preview, execute, (disclosure,)),),
                revalidate,
            ),
            self._revision,
        )
        try:
            decision = self._review(review)
        except (EOFError, KeyboardInterrupt):
            decision = Decision.CANCEL
        except Exception:
            self._authorization.cancel(self._turn)
            raise Rejected("The outbound review could not be completed.") from None
        result = self._authorization.decide(review, decision)
        if response is not None and result.outcome in {"completed", "failed"}:
            return response
        self._authorization.cancel(self._turn)
        raise Rejected(result.message)


@dataclass
class _Attempt:
    flow: Outbound
    provider: Provider
    purpose: str
    claimed: bool = False
    lock: Lock = field(default_factory=Lock)


_attempt: ContextVar[_Attempt | None] = ContextVar(
    "nova_outbound_attempt", default=None
)
_flow: ContextVar[Outbound | None] = ContextVar("nova_outbound_flow", default=None)


@contextmanager
def provider_request(provider: Provider, purpose: str) -> Iterator[None]:
    flow = _flow.get()
    if flow is None:
        raise Rejected("This provider request requires a trusted outbound review.")
    with flow.request(provider, purpose):
        yield


def _http_transport() -> httpx.BaseTransport:
    return httpx.HTTPTransport(retries=0, trust_env=False)


def _public_address(
    url: httpx.URL, begin_dns: Callable[[], None]
) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    host = url.raw_host.decode("ascii")
    try:
        addresses = [ipaddress.ip_address(host)]
    except ValueError:
        begin_dns()
        try:
            entries = socket.getaddrinfo(
                host,
                url.port or (443 if url.scheme == "https" else 80),
                type=socket.SOCK_STREAM,
            )
            addresses = [ipaddress.ip_address(entry[4][0]) for entry in entries]
        except (OSError, ValueError):
            raise ExecutionFailed("Could not resolve the reviewed website.") from None
    if not addresses or any(
        not address.is_global
        or address.is_multicast
        or address.is_reserved
        or address.is_loopback
        or address.is_link_local
        or address.is_private
        or (isinstance(address, ipaddress.IPv6Address) and address.scope_id is not None)
        for address in addresses
    ):
        raise ExecutionFailed(
            "The reviewed website resolves to a blocked network address."
        )
    return addresses[0]


def send(request: httpx.Request, provider: Provider) -> httpx.Response:
    attempt = _active_attempt(provider)
    with attempt.lock:
        if attempt.claimed:
            raise Rejected("Automatic repeat sends are blocked.")
        attempt.claimed = True
    try:
        body = request.content
    except httpx.RequestNotRead:
        raise Rejected("Streaming request bodies cannot be reviewed.") from None
    return attempt.flow._send(
        Disclosure(provider, attempt.purpose, request.method, str(request.url), body),
        request,
    )


def _active_attempt(provider: Provider) -> _Attempt:
    attempt = _attempt.get()
    if attempt is None or attempt.provider != provider:
        raise Rejected("This provider request requires a trusted outbound review.")
    return attempt


class GeminiModel:
    """Keep per-call SDK transport, callbacks and destination overrides private."""

    def __init__(self, model):
        self._model = model

    def bind_tools(self, tools):
        return GeminiModel(self._model.bind_tools(tools))

    def invoke(self, messages):
        from langchain_core.messages import AIMessage, convert_to_messages
        from langsmith import tracing_context

        _active_attempt("gemini")
        messages = convert_to_messages(messages)
        # LangChain's media conversion can download URLs before the SDK
        # reaches its configured transport. Only pass text and Gemini text
        # blocks carrying opaque signatures to that conversion step.
        for message in messages:
            if isinstance(message.content, str):
                continue
            if not isinstance(message, AIMessage) or any(
                not isinstance(block, str)
                and (
                    block.get("type") != "text"
                    or not isinstance(block.get("text"), str)
                    or block.keys() - {"type", "text", "extras", "index"}
                )
                for block in message.content
            ):
                raise Rejected("Gemini research accepts text-only messages.")
        with tracing_context(enabled=False):
            return self._model.invoke(messages)


class GeminiTransport(httpx.BaseTransport, httpx.AsyncBaseTransport):
    def handle_request(self, request: httpx.Request) -> httpx.Response:
        return send(request, "gemini")

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        raise Rejected("Gemini is available through synchronous reviewed research.")
