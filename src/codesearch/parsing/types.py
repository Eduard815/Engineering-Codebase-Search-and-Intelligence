"""Read out of a type annotation the classes a value of that type may be.

Only as far as answering "whose method is `value.method()`" needs: `Client`,
`Client | None` and `Optional["Client"]` all say Client. Something with
parameters is the thing itself, whatever it holds: `list[Client]` is a list and
`Stream[bytes]` a Stream. Anything too involved to read here gives no name at all.
"""

import re

_NAME = re.compile(r"[A-Za-z_][\w.]*\Z")
# Wrappers that say something about the value without changing what it is.
_TRANSPARENT = frozenset(
    {"Optional", "Union", "Annotated", "ClassVar", "Final", "Required", "NotRequired", "ReadOnly"}
)
_OPENING = "([{"
_CLOSING = ")]}"


def _split(text: str, separator: str) -> list[str]:
    """Split on the separator where it is not inside brackets or a string."""
    parts: list[str] = []
    depth = 0
    quote = ""
    start = 0
    for position, character in enumerate(text):
        if quote:
            if character == quote:
                quote = ""
        elif character in "\"'":
            quote = character
        elif character in _OPENING:
            depth += 1
        elif character in _CLOSING:
            depth -= 1
        elif character == separator and depth == 0:
            parts.append(text[start:position])
            start = position + 1
    parts.append(text[start:])
    return parts


def type_names(annotation: str) -> list[str]:
    """The dotted names an annotation stands for, in the order written, each once."""
    text = annotation.strip()
    # A forward reference: the annotation written as a string.
    while len(text) >= 2 and text[0] in "\"'" and text[-1] == text[0]:
        text = text[1:-1].strip()

    alternatives = _split(text, "|")
    if len(alternatives) > 1:
        members = alternatives
    elif text in ("", "None"):
        return []
    elif _NAME.match(text):
        return [text]
    else:
        wrapper, bracket, inside = text.partition("[")
        if not bracket or not inside.endswith("]"):
            return []
        wrapper = wrapper.strip()
        if wrapper.rsplit(".", 1)[-1] not in _TRANSPARENT:
            return [wrapper] if _NAME.match(wrapper) else []
        members = _split(inside[:-1], ",")
        if wrapper.endswith("Annotated"):
            members = members[:1]  # the rest is metadata, not a type

    names: list[str] = []
    for member in members:
        names += [name for name in type_names(member) if name not in names]
    return names
