"""Shared constants and helpers used across multiple web tool modules."""

from __future__ import annotations

_MAX_SNIPPET_CHARS = 500
_DEFAULT_FETCH_HEADERS = {"User-Agent": "NovaBot/0.1 (personal assistant; read-only)"}


def _truncate_on_word_boundary(text: str, max_chars: int = _MAX_SNIPPET_CHARS) -> str:
    """Truncate text to at most max_chars characters without splitting a word."""
    clean = " ".join(text.split())
    if len(clean) <= max_chars:
        return clean

    cutoff = max_chars - 3
    truncated = clean[:cutoff]
    last_space = truncated.rfind(" ")
    if last_space > 0:
        truncated = truncated[:last_space]
    return f"{truncated.rstrip()}..."
