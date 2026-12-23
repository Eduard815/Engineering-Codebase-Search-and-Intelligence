"""Keyword (BM25) side of retrieval: code-aware tokens as sparse vectors.

Qdrant applies the IDF part of BM25 at query time (the collection's sparse
vector is created with the IDF modifier). The term-frequency part, with its
saturation and length normalisation, is computed here.
"""

import re
import zlib
from collections import Counter
from dataclasses import dataclass

_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|[0-9]+")
# HTTPServerError -> HTTP, Server, Error; parseHTML5 -> parse, HTML, 5
_CAMEL_PART = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|[0-9]+")

# Standard BM25 parameters.
_K1 = 1.2
_B = 0.75
# Typical chunk length in tokens. Fixed rather than measured per repository so
# that vectors written by different indexing runs stay comparable.
AVERAGE_CHUNK_TOKENS = 150


@dataclass(frozen=True, slots=True)
class SparseVector:
    indices: list[int]
    values: list[float]


def tokenize(text: str) -> list[str]:
    """Lower-cased identifiers, each followed by the words it is made of.

    `validate_access_token` yields the full identifier, so an exact name matches
    strongly, and also `validate`, `access`, `token`, so a plain-language query
    can still find it.
    """
    tokens: list[str] = []
    for match in _WORD.finditer(text):
        word = match.group()
        parts = [part for piece in word.split("_") for part in _CAMEL_PART.findall(piece)]
        whole = word.strip("_").lower()
        if len(whole) > 1:
            tokens.append(whole)
        if len(parts) > 1:
            tokens.extend(part.lower() for part in parts if len(part) > 1)
    return tokens


def _index(token: str) -> int:
    return zlib.crc32(token.encode("utf-8"))


def document_vector(text: str) -> SparseVector:
    tokens = tokenize(text)
    length_norm = 1 - _B + _B * len(tokens) / AVERAGE_CHUNK_TOKENS
    weights: dict[int, float] = {}
    for token, count in Counter(tokens).items():
        weights[_index(token)] = count * (_K1 + 1) / (count + _K1 * length_norm)
    return SparseVector(indices=list(weights), values=list(weights.values()))


def query_vector(text: str) -> SparseVector:
    indices = sorted({_index(token) for token in tokenize(text)})
    return SparseVector(indices=indices, values=[1.0] * len(indices))
