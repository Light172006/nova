"""Recognize direct self-introductions without treating assistant guesses as facts."""
import re

NAME_QUESTION = re.compile(
    r"(?:what(?: is|['’]s)|do you (?:know|remember)|tell me) my name[?.!]*",
    re.IGNORECASE,
)
_WORD = r"[^\W\d_]+(?:[-'’][^\W\d_]+)*"
_INTRODUCTION = re.compile(
    rf"my name is (?P<name>{_WORD}(?: {_WORD}){{0,3}})[.!]?", re.IGNORECASE,
)


def introduced_name(text: str) -> str | None:
    match = _INTRODUCTION.fullmatch(text.strip())
    if not match:
        return None
    name = match["name"]
    if set(name.casefold().split()) & {"not", "unknown", "private", "and", "or", "a", "the"}:
        return None
    return name.title() if name.islower() else name
