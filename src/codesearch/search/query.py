"""Work out what kind of query this is: a name, a question naming something, or plain words.

Purely lexical, no index needed. The result decides how much the exact symbol
lookup counts when the search modes are combined.
"""

import re
from dataclasses import dataclass
from enum import StrEnum

_NAME = r"[A-Za-z_][A-Za-z0-9_]*"
_DOTTED = re.compile(rf"{_NAME}(?:\.{_NAME})*")
_BACKTICKED = re.compile(r"`([^`]+)`")
# A name or dotted name standing on its own, optionally written as a call.
_TOKEN = re.compile(rf"(?<![\w.]){_NAME}(?:\.{_NAME})*(?:\(\))?(?!\w)")
# camelCase or PascalCase with at least two parts: BasicAuth, URLPattern, iterLines.
_CAMEL = re.compile(r"[a-z0-9][A-Z]|[A-Z]{2,}[a-z]")
_CAPITALISED = re.compile(r"[A-Z][a-z0-9]+")


class QueryKind(StrEnum):
    # The whole query is one name: `AsyncClient`, `httpx.get`, `raise_for_status`.
    IDENTIFIER = "identifier"
    # A question that names something: "What does encode_request do?"
    MIXED = "mixed"
    # Plain words only: "how are redirects followed?"
    NATURAL = "natural"


@dataclass(frozen=True, slots=True)
class QueryAnalysis:
    kind: QueryKind
    # Tokens that are certainly code: they contain `_`, `.`, an inner capital,
    # or were written in backticks or with call parentheses.
    identifiers: tuple[str, ...] = ()
    # Capitalised single words ("Timeout", "Cookies"). These are names only if
    # the repository has a symbol called exactly that; the caller checks.
    maybe_identifiers: tuple[str, ...] = ()


def analyse(query: str) -> QueryAnalysis:
    text = query.strip()
    bare = text.strip("`").removesuffix("()")
    if _DOTTED.fullmatch(bare):
        return QueryAnalysis(QueryKind.IDENTIFIER, identifiers=(bare,))

    certain = [match.strip().removesuffix("()") for match in _BACKTICKED.findall(text)]
    possible: list[str] = []
    for match in _TOKEN.finditer(_BACKTICKED.sub(" ", text)):
        token = match.group()
        name = token.removesuffix("()")
        if token.endswith("()") or looks_like_code(name):
            certain.append(name)
        elif _CAPITALISED.fullmatch(name):
            possible.append(name)

    identifiers = tuple(dict.fromkeys(name for name in certain if name))
    maybe = tuple(dict.fromkeys(name for name in possible if name not in identifiers))
    kind = QueryKind.MIXED if identifiers else QueryKind.NATURAL
    return QueryAnalysis(kind, identifiers=identifiers, maybe_identifiers=maybe)


def looks_like_code(name: str) -> bool:
    """True for `raise_for_status`, `AsyncClient`, `Response.read`; false for `timeout`."""
    return "_" in name or _is_dotted_name(name) or _CAMEL.search(name) is not None


def _is_dotted_name(token: str) -> bool:
    """`Response.read` is a name; `e.g` and `i.e` are abbreviations."""
    parts = token.split(".")
    return len(parts) > 1 and any(len(part) > 1 for part in parts)
