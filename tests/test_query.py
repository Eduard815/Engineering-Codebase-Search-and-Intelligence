import pytest

from codesearch.search.query import QueryKind, analyse, looks_like_code


@pytest.mark.parametrize(
    "query",
    [
        "AsyncClient",
        "raise_for_status",
        "httpx.get",
        "httpx._urlparse.urlparse",
        "Headers.get",
        "codes",
        "`AsyncClient`",
        "calculate_price()",
        "  URL  ",
    ],
)
def test_a_single_name_is_an_identifier_query(query: str) -> None:
    analysis = analyse(query)

    assert analysis.kind == QueryKind.IDENTIFIER
    assert analysis.identifiers == (query.strip().strip("`").removesuffix("()"),)


@pytest.mark.parametrize(
    ("query", "identifiers"),
    [
        ("What does encode_request do?", ("encode_request",)),
        ("Where is the BasicAuth class defined?", ("BasicAuth",)),
        ("Show me the implementation of Response.iter_lines", ("Response.iter_lines",)),
        ("How does URLPattern decide whether a URL matches?", ("URLPattern",)),
        ("What is the value of DEFAULT_MAX_REDIRECTS?", ("DEFAULT_MAX_REDIRECTS",)),
        ("what calls `send` and _same_origin?", ("send", "_same_origin")),
        ("who uses calculate_price() and calculate_price?", ("calculate_price",)),
    ],
)
def test_names_inside_a_question_are_found(query: str, identifiers: tuple[str, ...]) -> None:
    analysis = analyse(query)

    assert analysis.kind == QueryKind.MIXED
    assert analysis.identifiers == identifiers


@pytest.mark.parametrize(
    "query",
    [
        "how are redirects followed?",
        "How is the HTTP method changed when following a 303 See Other response?",
        "Where is the WWW-Authenticate challenge from the server parsed?",
        "How do I turn on HTTP/2 support?",
        "what happens with a 4xx or 5xx status, e.g. a 404?",
        "byte chunker",
    ],
)
def test_plain_words_are_a_natural_query(query: str) -> None:
    analysis = analyse(query)

    assert analysis.kind == QueryKind.NATURAL
    assert analysis.identifiers == ()


def test_capitalised_words_are_only_possible_names() -> None:
    analysis = analyse("What arguments does the Timeout constructor accept?")

    assert analysis.kind == QueryKind.NATURAL
    assert analysis.maybe_identifiers == ("What", "Timeout")


def test_acronyms_are_not_names() -> None:
    analysis = analyse("How is a JSON body sent over TLS to a URL?")

    assert analysis.identifiers == ()
    assert analysis.maybe_identifiers == ("How",)


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("raise_for_status", True),
        ("AsyncClient", True),
        ("Response.read", True),
        ("URLPattern", True),
        ("timeout", False),
        ("Timeout", False),
        ("URL", False),
    ],
)
def test_looks_like_code(name: str, expected: bool) -> None:
    assert looks_like_code(name) is expected
