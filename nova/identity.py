"""Extract explicit user statements and match direct questions to the same key."""
import re

_WORD = r"[^\W\d_]+(?:[-'’][^\W\d_]+)*"
_INTRODUCTION = re.compile(
    rf"my name is (?P<name>{_WORD}(?: {_WORD}){{0,3}})[.!]?", re.IGNORECASE,
)
# Match categories, not a list of particular foods, hobbies, etc. Use the same
# grammar for both sides so "fav programming language" stays distinct from "fav language".
_PREFERENCE = r"(?:fav|fave|favorite|favourite|preferred) [\w-]+(?: [\w-]+){0,5}?"
_STATEMENT = re.compile(
    rf"(?:actually,? )?my (?P<key>{_PREFERENCE}) is (?:now )?(?P<value>[^.!?;\n]{{1,120}})[.!]?",
    re.IGNORECASE,
)
_QUESTION = re.compile(
    rf"(?:what(?: is|['’]?s)|do you (?:know|remember)|tell me|remind me of) "
    rf"my (?P<key>name|{_PREFERENCE})[?.!]*",
    re.IGNORECASE,
)


def _key(label: str) -> str:
    label = label.casefold()
    if label == "name":
        return label
    kind, category = label.split(" ", 1)
    if kind.startswith("fav"):
        kind = "favorite"
    category = {"activity": "thing to do", "colour": "color"}.get(category, category)
    return f"{kind} {category}"


def introduced_name(text: str) -> str | None:
    match = _INTRODUCTION.fullmatch(text.strip())
    if not match:
        return None
    name = match["name"]
    if set(name.casefold().split()) & {"not", "unknown", "private", "and", "or", "a", "the"}:
        return None
    return name.title() if name.islower() else name


def stated_fact(text: str) -> tuple[str, str] | None:
    """Only parse standalone first-person statements from raw user input."""
    text = " ".join(text.split())
    name = introduced_name(text)
    if name:
        return "name", name
    match = _STATEMENT.fullmatch(text)
    if not match:
        return None
    value = match["value"].strip()
    if re.search(r"\b(?:not|never|no longer|maybe|probably|if|but|and my)\b", value, re.I):
        return None
    return _key(match["key"]), value


def question_key(text: str) -> str | None:
    match = _QUESTION.fullmatch(" ".join(text.split()))
    return _key(match["key"]) if match else None
