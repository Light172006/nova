"""Shared constants and helpers used across multiple web tool modules."""

from __future__ import annotations

from langchain_core.tools import StructuredTool
from langsmith import tracing_context

_MAX_SNIPPET_CHARS = 500


class _LocalTool(StructuredTool):
    def run(self, *args, **kwargs):
        with tracing_context(enabled=False):
            return super().run(*args, **kwargs)

    async def arun(self, *args, **kwargs):
        with tracing_context(enabled=False):
            return await super().arun(*args, **kwargs)


def tool(function):
    return _LocalTool.from_function(function)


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
