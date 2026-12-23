"""Language-independent result of parsing one source file."""

from dataclasses import dataclass, field
from enum import StrEnum


class SymbolKind(StrEnum):
    MODULE = "module"
    CLASS = "class"
    FUNCTION = "function"
    METHOD = "method"
    VARIABLE = "variable"


class ReferenceKind(StrEnum):
    CALL = "call"
    INHERIT = "inherit"
    DECORATOR = "decorator"


@dataclass(frozen=True, slots=True)
class ParsedSymbol:
    kind: SymbolKind
    name: str
    qualified_name: str
    # 1-based, inclusive. For a decorated definition the range starts at the
    # first decorator, so the lines can be shown or cited as one unit.
    start_line: int
    end_line: int
    signature: str | None = None
    docstring: str | None = None
    # Qualified name of the enclosing symbol; None only for the module itself.
    parent: str | None = None


@dataclass(frozen=True, slots=True)
class ParsedImport:
    # "a.b" for `import a.b` and `from a.b import c`; "" for `from . import c`.
    module: str
    # The imported name for `from ... import name`; None for `import a.b`.
    name: str | None
    alias: str | None
    # Number of leading dots: 0 for absolute imports.
    level: int
    line: int
    # Qualified name of the symbol the import statement sits in.
    scope: str


@dataclass(frozen=True, slots=True)
class ParsedReference:
    """A use of some name, kept as written. Resolving it to a symbol is a later step."""

    kind: ReferenceKind
    # Dotted text as it appears in the source: "foo", "self.bar", "module.func".
    # "?.name" when the receiver is an arbitrary expression, e.g. `make().name()`.
    target: str
    line: int
    # Qualified name of the symbol the reference occurs in.
    source: str


# The name under which a function's return annotation is recorded among its bindings.
# A keyword, so no variable can be called this.
RETURN = "return"
# Recorded as the type where a name is given a value that cannot be read off the
# code. Kept only beside a type that can: it says the name may hold something else too.
UNKNOWN = "?"
# Ends a type that is the result of calling what is named.
CALLED = "()"


@dataclass(frozen=True, slots=True)
class ParsedBinding:
    """What a name is known to hold, as written: its annotation, or what it was assigned.

    Kept as text, like references. Which class the text means is worked out later,
    together with everything else that needs the whole repository.
    """

    # Qualified name of the function, class or module the name belongs to. An
    # attribute set on `self` belongs to the class, whichever method sets it.
    scope: str
    # `client`; `self.transport` for an attribute of the instance; RETURN for what
    # the function itself returns.
    name: str
    # `Client` or `httpx.Client` from an annotation. `Client()` with the brackets
    # where the name was assigned the result of that call: an instance, if Client
    # is a class; if a function, whatever its own return annotation says.
    type: str
    line: int


@dataclass(slots=True)
class ParsedFile:
    path: str
    language: str
    module_name: str
    line_count: int
    # True when the parser had to recover from a syntax error somewhere in the file.
    has_errors: bool = False
    symbols: list[ParsedSymbol] = field(default_factory=list)
    imports: list[ParsedImport] = field(default_factory=list)
    references: list[ParsedReference] = field(default_factory=list)
    bindings: list[ParsedBinding] = field(default_factory=list)
