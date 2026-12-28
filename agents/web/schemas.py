"""Pydantic v2 schemas, JSON extraction, and source-grounding for Nova's web agent."""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date, datetime
from email.utils import parsedate_to_datetime
from typing import Literal
from urllib.parse import urlparse, urlsplit, urlunsplit

from nova.contracts import AgentResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_UNVERIFIED_SOURCE_CAVEAT = "Some cited sources could not be verified and were removed."


def _truncate(text: str, max_chars: int, *, collapse_whitespace: bool = True) -> str:
    """Normalize whitespace and trim text on a word boundary within max_chars."""
    clean = " ".join(text.split()) if collapse_whitespace else text.strip()
    if len(clean) <= max_chars:
        return clean
    if max_chars <= 3:
        return clean[:max_chars]

    trimmed = clean[: max_chars - 3]
    last_ws = max(trimmed.rfind(" "), trimmed.rfind("\n"), trimmed.rfind("\t"))
    if last_ws > 0:
        trimmed = trimmed[:last_ws]
    return f"{trimmed.rstrip()}..."


def _normalize_url(url: str) -> str:
    """Normalize a URL for comparison by stripping its fragment and trailing slash."""
    parts = urlsplit(url.strip())
    return urlunsplit(
        (parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip("/"), parts.query, "")
    )


def _normalize_published_date(raw: str) -> str:
    """Normalize a date/timestamp string to YYYY-MM-DD or 'unknown'."""
    value = raw.strip()
    if not value or value.lower() == "unknown":
        return "unknown"

    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        pass

    try:
        iso_candidate = value[:-1] + "+00:00" if value.endswith("Z") else value
        return datetime.fromisoformat(iso_candidate).date().isoformat()
    except ValueError:
        pass

    try:
        return parsedate_to_datetime(value).date().isoformat()
    except (TypeError, ValueError):
        return "unknown"


class Source(BaseModel):
    """Single source citation returned by the web agent."""

    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    title: str
    url: str
    published: str = "unknown"

    @field_validator("title")
    @classmethod
    def _clean_title(cls, value: str) -> str:
        return _truncate(value, 200, collapse_whitespace=True)

    @field_validator("url")
    @classmethod
    def _validate_http_url(cls, value: str) -> str:
        parsed = urlparse(value)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
            raise ValueError("Source URL must start with http:// or https://.")
        return value

    @field_validator("published", mode="before")
    @classmethod
    def _clean_published(cls, value: object) -> str:
        if value is None:
            return "unknown"
        if not isinstance(value, str):
            raise ValueError("published must be a string.")
        return _normalize_published_date(value)

    @model_validator(mode="after")
    def _fallback_empty_title(self) -> Source:
        if not self.title:
            hostname = urlparse(self.url).hostname or "unknown"
            self.title = _truncate(hostname, 200, collapse_whitespace=True)
        return self


def remap_citations(text: str, numbers: dict[int, int]) -> str:
    """Rewrite all references in one pass, so a removed ID can never be reused."""
    def replace(match: re.Match) -> str:
        number = numbers.get(int(match[1]))
        return f"[{number}]" if number else "[unverified]"

    return re.sub(r"\[([0-9]{1,9})\]", replace, text)


class WebResult(BaseModel):
    """Structured findings payload produced by the web agent."""

    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    summary: str
    key_points: list[str] = Field(default_factory=list)
    sources: list[Source] = Field(default_factory=list)
    caveats: str = ""

    @field_validator("summary")
    @classmethod
    def _clean_summary(cls, value: str) -> str:
        return _truncate(value, 1200, collapse_whitespace=True)

    @field_validator("key_points")
    @classmethod
    def _clean_key_points(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        for item in value:
            trimmed = _truncate(item, 300, collapse_whitespace=True)
            if trimmed:
                cleaned.append(trimmed)
                if len(cleaned) == 8:
                    break
        return cleaned

    @model_validator(mode="after")
    def _dedupe_and_cap_sources(self) -> WebResult:
        self.filter_sources()
        return self

    def filter_sources(self, allowed: set[str] | None = None) -> None:
        kept = []
        positions = {}
        numbers = {}
        for old, source in enumerate(self.sources, 1):
            key = _normalize_url(source.url)
            if allowed is not None and key not in allowed:
                continue
            if key not in positions:
                if len(kept) >= 5:
                    continue
                kept.append(source)
                positions[key] = len(kept)
            numbers[old] = positions[key]
        self.sources = kept
        self.summary = _truncate(remap_citations(self.summary, numbers), 1200)
        self.key_points = [_truncate(remap_citations(p, numbers), 300) for p in self.key_points]
        self.caveats = _truncate(remap_citations(self.caveats, numbers), 500, collapse_whitespace=False)

    @field_validator("caveats")
    @classmethod
    def _clean_caveats(cls, value: str) -> str:
        return _truncate(value, 500, collapse_whitespace=False)


class WebAgentResponse(AgentResponse[WebResult]):
    @model_validator(mode="after")
    def _validate_status_requirements(self) -> WebAgentResponse:
        if not self.result.summary:
            raise ValueError(f"status '{self.status}' requires a non-empty result.summary.")
        if self.status == "success" and not self.result.sources:
            raise ValueError("status 'success' requires at least one source in result.sources.")
        return self

    @classmethod
    def failure(cls, reason: str, needs_followup: bool = True) -> WebAgentResponse:
        """Construct a validated error response for fallback handling."""
        clean_reason = _truncate(reason, 1200, collapse_whitespace=True) or "Unknown error."
        return cls(
            status="error",
            result=WebResult(summary=clean_reason),
            needs_followup=needs_followup,
        )


def extract_json_object(text: str) -> str:
    """Extract the first balanced JSON object from raw model output."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("No JSON object found in empty output.")

    cleaned = text.strip()
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", cleaned, re.IGNORECASE)
    first_brace = cleaned.find("{")
    if fence_match and (first_brace == -1 or fence_match.start() < first_brace):
        cleaned = fence_match.group(1).strip()

    start = cleaned.find("{")
    if start == -1:
        raise ValueError("No JSON object found in model output.")

    depth = 0
    in_string = False
    escape = False
    for idx in range(start, len(cleaned)):
        ch = cleaned[idx]
        if in_string:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            continue

        if ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return cleaned[start : idx + 1]

    raise ValueError("No complete JSON object found in model output.")


def ground_sources(
    response: WebAgentResponse, seen_urls: Iterable[str]
) -> WebAgentResponse:
    """Drop sources not observed in tool outputs and downgrade status if needed."""
    normalized_seen = {
        _normalize_url(u) for u in seen_urls if isinstance(u, str) and u.strip()
    }
    result = response.result.model_copy()
    result.filter_sources(normalized_seen)
    if len(result.sources) == len(response.result.sources):
        return response

    existing_caveats = result.caveats
    combined_caveats = (
        f"{existing_caveats} {_UNVERIFIED_SOURCE_CAVEAT}".strip()
        if existing_caveats
        else _UNVERIFIED_SOURCE_CAVEAT
    )
    new_status: Literal["success", "partial", "error"] = (
        "partial" if response.status == "success" and not result.sources else response.status
    )

    return WebAgentResponse(
        status=new_status,
        result=WebResult(
            summary=result.summary,
            key_points=result.key_points,
            sources=result.sources,
            caveats=_truncate(combined_caveats, 500, collapse_whitespace=False),
        ),
        needs_followup=response.needs_followup,
    )
