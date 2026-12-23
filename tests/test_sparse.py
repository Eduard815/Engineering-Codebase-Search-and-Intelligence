import pytest

from codesearch.indexing.sparse import document_vector, query_vector, tokenize


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("validate_access_token", ["validate_access_token", "validate", "access", "token"]),
        ("PaymentService", ["paymentservice", "payment", "service"]),
        ("HTTPServerError", ["httpservererror", "http", "server", "error"]),
        ("parseHTML5", ["parsehtml5", "parse", "html"]),
        ("__init__", ["init"]),
        ("TAX_RATE = 0.19", ["tax_rate", "tax", "rate", "19"]),
        ("Where is JWT validation?", ["where", "is", "jwt", "validation"]),
        ("x = a + b", []),
    ],
)
def test_tokenize(text: str, expected: list[str]) -> None:
    assert tokenize(text) == expected


def test_query_matches_document_on_whole_identifier_and_on_its_words() -> None:
    document = set(document_vector("def validate_access_token(token): ...").indices)

    assert set(query_vector("validate_access_token").indices) <= document
    assert set(query_vector("access token").indices) <= document
    assert not set(query_vector("payment").indices) & document


def test_term_frequency_saturates() -> None:
    once = document_vector("token " + "filler " * 50)
    often = document_vector("token " * 20 + "filler " * 31)
    token = query_vector("token").indices[0]

    weight_once = once.values[once.indices.index(token)]
    weight_often = often.values[often.indices.index(token)]

    assert weight_once < weight_often < 20 * weight_once


def test_empty_text_gives_empty_vectors() -> None:
    assert document_vector("").indices == []
    assert query_vector("?!").indices == []
