"""Normalize presentation artifacts in C and C++ proposals."""

import re

_C_SUFFIXES = {".c", ".h", ".cc", ".cpp", ".cxx", ".hh", ".hpp", ".hxx"}
_FENCE = re.compile(
    r"\s*(?P<fence>`{3,}|~{3,})[ \t]*(?:[\w+#.-]+)?[ \t]*\n"
    r"(?P<body>(?:.*?\n)?)[ \t]*(?P=fence)[ \t]*\s*",
    re.DOTALL,
)
_C_TOKEN = re.compile(
    r'//(?:\\\n|[^\n])*|/\*.*?\*/'
    r'|R"(?P<delimiter>[^\s()\\]{0,16})\(.*?\)(?P=delimiter)"'
    r"""|'(?:\\.|[^'\\\n])*'"""
    r'|"(?P<string>(?:\\.|[^"\\])*)"',
    re.DOTALL,
)


def normalize_source(suffix: str, source: str) -> str:
    """Unwrap one fenced proposal and escape bare newlines in ordinary strings."""
    if suffix.casefold() not in _C_SUFFIXES:
        return source
    if wrapper := _FENCE.fullmatch(source):
        source = wrapper["body"]

    def escape_newlines(match: re.Match[str]) -> str:
        if match["string"] is None:
            return match[0]
        # Consume each existing escape as a unit, including line continuations.
        content = re.sub(r'\\[\s\S]|\n',
                         lambda token: r"\n" if token[0] == "\n" else token[0],
                         match["string"])
        return f'"{content}"'

    return _C_TOKEN.sub(escape_newlines, source)
