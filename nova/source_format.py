"""Normalize and check Python, C and C++ proposals before they can be approved."""

import ast
import re
import textwrap

_C_SUFFIXES = {".c", ".h", ".cc", ".cpp", ".cxx", ".hh", ".hpp", ".hxx"}
_C_TOKEN = re.compile(
    r'//(?:\\\n|[^\\\n]|\\(?!\n))*|/\*.*?(?:\*/|\Z)'
    r'|R"(?P<delimiter>[^\s()\\]{0,16})\(.*?\)(?P=delimiter)"'
    r"""|(?P<char>(?<!\w)(?:u8|[LuU])?'(?:\\.|[^'\\])*')"""
    r'|(?P<string>"(?:\\.|[^"\\])*")'
    r'|(?P<fence>^[ \t]*(?:`{3,}|~{3,})[^\n]*$|`{3,})',
    re.DOTALL | re.MULTILINE,
)
_FENCE = re.compile(r"[ \t]*(?P<marker>`{3,}|~{3,})[ \t]*(?P<info>[^\n]*?)\s*")
_ESCAPE = re.compile(r"\\[\s\S]|\n")


class SourceFormatError(ValueError):
    """The model response needs a formatting or syntax correction."""


def _unwrap_fences(source: str) -> str:
    # Scan tokens first so fence-like lines in comments and raw strings stay intact.
    fences = [token for token in _C_TOKEN.finditer(source) if token["fence"] is not None]
    if not fences:
        return source
    if len(fences) == 2:
        first, last = fences
        opening = _FENCE.fullmatch(first[0])
        closing = _FENCE.fullmatch(last[0])
        if (
            opening and closing and not closing["info"]
            and closing["marker"].startswith(opening["marker"])
            and not source[:first.start()].strip() and not source[last.end():].strip()
        ):
            return source[first.end() + 1:last.start()]
    raise SourceFormatError("The proposal contains stray Markdown fences. Return only source code.")


def normalize_source(suffix: str, source: str) -> str:
    """Strip an outer wrapper and escape bare newlines inside ordinary literals."""
    if suffix.casefold() not in _C_SUFFIXES:
        return source

    clean = _unwrap_fences(source.removeprefix("\ufeff"))

    def escape_newlines(match: re.Match[str]) -> str:
        if match["string"] is None and match["char"] is None:
            return match[0]
        return _ESCAPE.sub(lambda token: r"\n" if token[0] == "\n" else token[0], match[0])

    return _C_TOKEN.sub(escape_newlines, clean)


def check_python(source: str, *, excerpt: bool = False) -> None:
    try:
        if excerpt:
            # A selection can be a function body. Never fetch surrounding lines.
            ast.parse(textwrap.dedent(source))
        else:
            compile(source, "<proposal>", "exec", dont_inherit=True)
    except (SyntaxError, ValueError, RecursionError) as exc:
        line = getattr(exc, "lineno", None) or 1
        raise SourceFormatError(
            f"Invalid Python syntax near line {line}. Return complete Python statements."
        ) from exc


def check_new_source(suffix: str, source: bytes) -> None:
    """Check a complete source proposal without executing it."""
    suffix = suffix.casefold()
    if suffix in {".py", ".pyw"}:
        check_python(source.decode("utf-8-sig"))
        return
    if suffix not in _C_SUFFIXES:
        return

    from tree_sitter import Language, Parser

    if suffix in {".c", ".h"}:
        import tree_sitter_c

        tree = Parser(Language(tree_sitter_c.language())).parse(source)
        if not tree.root_node.has_error:
            return
    if suffix != ".c":
        import tree_sitter_cpp

        tree = Parser(Language(tree_sitter_cpp.language())).parse(source)
        if not tree.root_node.has_error:
            return

    node = tree.root_node
    while not (node.is_error or node.is_missing):
        node = next(child for child in node.children if child.has_error)
    raise SourceFormatError(
        f"The C/C++ parser found invalid or incomplete syntax near line {node.start_point.row + 1}. "
        "Keep the code logic and correct the syntax, including broken lines."
    )
