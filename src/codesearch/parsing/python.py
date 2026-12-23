"""Extract symbols, imports and references from Python source with Tree-sitter."""

import inspect
import re
from dataclasses import dataclass

import tree_sitter_python
from tree_sitter import Language, Node, Parser

from codesearch.parsing.model import (
    CALLED,
    RETURN,
    UNKNOWN,
    ParsedBinding,
    ParsedFile,
    ParsedImport,
    ParsedReference,
    ParsedSymbol,
    ReferenceKind,
    SymbolKind,
)
from codesearch.parsing.types import type_names

LANGUAGE = "python"

_PYTHON = Language(tree_sitter_python.language())

_DEFINITIONS = {"function_definition", "class_definition"}
_IMPORTS = {"import_statement", "import_from_statement", "future_import_statement"}
_MAX_VARIABLE_SIGNATURE = 200
# Reading what a value is: these stand for what is inside them,
_UNWRAPPED = {"await", "parenthesized_expression", "assignment"}
# these for either of two values,
_EITHER = {"conditional_expression", "boolean_operator"}
# and these are built in, so of no class a repository could define.
_BUILT_IN_VALUES = {
    "none",
    "true",
    "false",
    "integer",
    "float",
    "string",
    "concatenated_string",
    "list",
    "dictionary",
    "set",
    "tuple",
    "list_comprehension",
    "dictionary_comprehension",
    "set_comprehension",
    "generator_expression",
    "comparison_operator",
    "not_operator",
    "lambda",
    "ellipsis",
}
_PATTERNS = {"pattern_list", "tuple_pattern", "list_pattern", "list_splat_pattern"}
_LOOPS = {"for_statement", "for_in_clause"}


@dataclass(frozen=True, slots=True)
class _Scope:
    qualified_name: str
    kind: SymbolKind


def parse_python(source: bytes, path: str, module_name: str) -> ParsedFile:
    tree = Parser(_PYTHON).parse(source)
    root = tree.root_node
    line_count = source.count(b"\n") + (0 if source.endswith(b"\n") or not source else 1)

    parsed = ParsedFile(
        path=path,
        language=LANGUAGE,
        module_name=module_name,
        line_count=line_count,
        has_errors=root.has_error,
    )
    parsed.symbols.append(
        ParsedSymbol(
            kind=SymbolKind.MODULE,
            name=module_name.rsplit(".", 1)[-1],
            qualified_name=module_name,
            start_line=1,
            end_line=max(line_count, 1),
            docstring=_docstring(root),
        )
    )

    _Extractor(parsed).run(root, _Scope(module_name, SymbolKind.MODULE))

    parsed.symbols.sort(key=lambda s: (s.start_line, s.end_line, s.qualified_name))
    parsed.imports.sort(key=lambda i: (i.line, i.module, i.name or ""))
    parsed.references.sort(key=lambda r: (r.line, r.kind, r.target))
    parsed.bindings = _worth_keeping(parsed, module_name)
    parsed.bindings.sort(key=lambda b: (b.line, b.scope, b.name, b.type))
    return parsed


class _Extractor:
    def __init__(self, parsed: ParsedFile) -> None:
        self._parsed = parsed
        # Explicit stack instead of recursion: generated code can nest
        # expressions deeper than Python's recursion limit.
        self._pending: list[tuple[Node, _Scope]] = []
        # function -> parameter -> its annotated types, for `self.x = parameter`.
        self._parameters: dict[str, dict[str, list[str]]] = {}

    def run(self, root: Node, scope: _Scope) -> None:
        self._pending.append((root, scope))
        while self._pending:
            node, node_scope = self._pending.pop()
            self._visit(node, node_scope)

    def _visit(self, node: Node, scope: _Scope) -> None:
        if node.type == "decorated_definition":
            self._decorated(node, scope)
        elif node.type in _DEFINITIONS:
            self._definition(node, scope, start_line=_start_line(node))
        elif node.type in _IMPORTS:
            self._imports(node, scope)
        elif node.type == "call":
            self._call(node, scope)
            self._descend(node, scope)
        elif node.type == "assignment":
            self._assignment(node, scope)
            self._descend(node, scope)
        elif node.type == "with_item":
            self._with_item(node, scope)
            self._descend(node, scope)
        elif node.type in _LOOPS:
            self._unknown(node.child_by_field_name("left"), scope)
            self._descend(node, scope)
        elif node.type == "named_expression":
            self._named_expression(node, scope)
            self._descend(node, scope)
        else:
            self._descend(node, scope)

    def _descend(self, node: Node, scope: _Scope) -> None:
        self._pending.extend((child, scope) for child in node.named_children)

    def _decorated(self, node: Node, scope: _Scope) -> None:
        definition = node.child_by_field_name("definition")
        if definition is None:  # only on a syntax error inside the decorators
            self._descend(node, scope)
            return

        symbol = self._definition(definition, scope, start_line=_start_line(node))
        for decorator in node.named_children:
            if decorator.type != "decorator" or not decorator.named_children:
                continue
            expression = decorator.named_children[0]
            arguments: Node | None = None
            if expression.type == "call":
                arguments = expression.child_by_field_name("arguments")
                callee = expression.child_by_field_name("function")
                if callee is None:
                    continue
                expression = callee
            target = _callee_text(expression)
            if target is not None:
                self._reference(ReferenceKind.DECORATOR, target, decorator, symbol)
            if arguments is not None:
                # Calls inside the decorator's arguments run in the outer scope.
                self._pending.append((arguments, scope))

    def _definition(self, node: Node, scope: _Scope, *, start_line: int) -> str:
        """Record a function or class and queue its body. Returns its qualified name."""
        name_node = node.child_by_field_name("name")
        name = _text(name_node) if name_node is not None else "<anonymous>"
        qualified_name = f"{scope.qualified_name}.{name}"

        if node.type == "class_definition":
            kind = SymbolKind.CLASS
        elif scope.kind == SymbolKind.CLASS:
            kind = SymbolKind.METHOD
        else:
            kind = SymbolKind.FUNCTION

        body = node.child_by_field_name("body")
        self._parsed.symbols.append(
            ParsedSymbol(
                kind=kind,
                name=name,
                qualified_name=qualified_name,
                start_line=start_line,
                end_line=_end_line(node),
                signature=_signature(node),
                docstring=_docstring(body) if body is not None else None,
                parent=scope.qualified_name,
            )
        )

        if kind != SymbolKind.CLASS:
            self._signature_types(node, qualified_name)

        inner = _Scope(qualified_name, kind)
        for child in node.named_children:
            if child == body:
                self._pending.append((child, inner))
            elif child.type == "argument_list" and kind == SymbolKind.CLASS:
                self._superclasses(child, qualified_name, scope)
            elif child != name_node:
                # Parameter defaults and annotations are evaluated in the outer scope.
                self._pending.append((child, scope))
        return qualified_name

    def _superclasses(self, node: Node, class_name: str, scope: _Scope) -> None:
        for base in node.named_children:
            if base.type == "keyword_argument":  # metaclass=..., not a base class
                self._pending.append((base, scope))
                continue
            target = _dotted_name(base)
            if target is not None:
                self._reference(ReferenceKind.INHERIT, target, base, class_name)
            else:  # e.g. Generic[T] or a call producing the base class
                self._pending.append((base, scope))

    def _call(self, node: Node, scope: _Scope) -> None:
        callee = node.child_by_field_name("function")
        if callee is None:
            return
        target = _callee_text(callee)
        if target is not None:
            self._reference(ReferenceKind.CALL, target, node, scope.qualified_name)

    def _signature_types(self, node: Node, function: str) -> None:
        """What the annotations of a function say its parameters and its result are."""
        declared: dict[str, list[str]] = {}
        parameters = node.child_by_field_name("parameters")
        for parameter in parameters.named_children if parameters is not None else ():
            name_node: Node | None
            if parameter.type == "identifier":
                name_node = parameter
            elif parameter.type in ("default_parameter", "typed_default_parameter"):
                name_node = parameter.child_by_field_name("name")
            elif parameter.type == "typed_parameter":
                name_node = parameter.named_children[0] if parameter.named_children else None
            else:
                continue
            # `*args: T` and `**kwargs: T` hold a tuple and a dict, not a T.
            if name_node is None or name_node.type != "identifier":
                continue
            name = _text(name_node)
            declared[name] = _annotated(parameter.child_by_field_name("type"))
            self._bind(function, name, declared[name], parameter)
        self._parameters[function] = declared

        returned = node.child_by_field_name("return_type")
        if returned is not None:
            self._bind(function, RETURN, _annotated(returned), returned)

    def _bind(self, scope: str, name: str, types: list[str], node: Node) -> None:
        self._parsed.bindings += [
            ParsedBinding(scope=scope, name=name, type=written, line=_start_line(node))
            for written in types
        ]

    def _bound_name(self, target: Node, scope: _Scope) -> tuple[str, str] | None:
        """Where a binding of this assignment target belongs and under what name."""
        if target.type == "identifier":
            if scope.kind == SymbolKind.CLASS:
                # Declared in the class body, held by every instance.
                return scope.qualified_name, f"self.{_text(target)}"
            return scope.qualified_name, _text(target)
        if target.type == "attribute" and scope.kind == SymbolKind.METHOD:
            owner = target.child_by_field_name("object")
            attribute = target.child_by_field_name("attribute")
            # `cls.engine = Engine()` in a class method: every instance sees it too.
            if owner is not None and attribute is not None and _text(owner) in ("self", "cls"):
                return scope.qualified_name.rpartition(".")[0], f"self.{_text(attribute)}"
        return None

    def _value_types(self, value: Node | None, scope: _Scope) -> list[str]:
        """What an assigned expression is: names to look up where that can be read
        off it, UNKNOWN where it cannot, and nothing for None or a literal."""
        names: list[str] = []
        pending = [value]
        while pending:
            node = pending.pop()
            while node is not None and node.type in _UNWRAPPED:
                if node.type == "assignment":  # `a = b = Client()`
                    node = node.child_by_field_name("right")
                else:
                    node = node.named_children[0] if node.named_children else None
            if node is not None and node.type in _EITHER and len(node.named_children) > 1:
                # `given or Default()`, `One() if fast else Other()`
                pending += [node.named_children[0], node.named_children[-1]]
                continue
            names += [name for name in self._one_value(node, scope) if name not in names]
        return names

    def _one_value(self, value: Node | None, scope: _Scope) -> list[str]:
        if value is None:
            return [UNKNOWN]
        if value.type in _BUILT_IN_VALUES:
            return []
        if value.type == "call":
            # `Client(...)`: an instance of it, if Client turns out to be a class;
            # what it returns, if it is a function with an annotation.
            callee = value.child_by_field_name("function")
            dotted = _dotted_name(callee) if callee is not None else None
            return [dotted + CALLED] if dotted is not None else [UNKNOWN]
        if value.type == "identifier":
            # `self.transport = transport`: whatever the parameter was declared as.
            return self._parameters.get(scope.qualified_name, {}).get(_text(value), [UNKNOWN])
        return [UNKNOWN]

    def _unknown(self, target: Node | None, scope: _Scope) -> None:
        """The names in an assignment target are given values that cannot be read."""
        pending = [target] if target is not None else []
        while pending:
            node = pending.pop()
            bound = self._bound_name(node, scope)
            if bound is not None:
                self._bind(*bound, [UNKNOWN], node)
            elif node.type in _PATTERNS:
                pending.extend(node.named_children)

    def _named_expression(self, node: Node, scope: _Scope) -> None:
        name = node.child_by_field_name("name")
        bound = self._bound_name(name, scope) if name is not None else None
        if bound is not None:
            types = self._value_types(node.child_by_field_name("value"), scope)
            self._bind(*bound, types, node)

    def _with_item(self, node: Node, scope: _Scope) -> None:
        # `with Client(...) as client`: taken to be the Client, as it nearly always is.
        value = node.child_by_field_name("value")
        if value is None or value.type != "as_pattern" or len(value.named_children) < 2:
            return
        entered, alias = value.named_children[0], value.named_children[-1]
        target = alias.named_children[0] if alias.named_children else None
        if target is not None and target.type == "identifier":
            types = self._value_types(entered, scope)
            self._bind(scope.qualified_name, _text(target), types, node)
        else:
            self._unknown(target, scope)

    def _assignment(self, node: Node, scope: _Scope) -> None:
        left = node.child_by_field_name("left")
        if left is None:
            return
        bound = self._bound_name(left, scope)
        if bound is not None:
            annotation = node.child_by_field_name("type")
            types = (
                _annotated(annotation)
                if annotation is not None
                else self._value_types(node.child_by_field_name("right"), scope)
            )
            self._bind(*bound, types, node)
        else:
            self._unknown(left, scope)  # `first, second = pair()`

        # Only module and class attributes are symbols; locals are not.
        if scope.kind not in (SymbolKind.MODULE, SymbolKind.CLASS):
            return
        if left.type != "identifier":
            return
        name = _text(left)
        first_line = _text(node).split("\n", 1)[0].strip()
        self._parsed.symbols.append(
            ParsedSymbol(
                kind=SymbolKind.VARIABLE,
                name=name,
                qualified_name=f"{scope.qualified_name}.{name}",
                start_line=_start_line(node),
                end_line=_end_line(node),
                signature=first_line[:_MAX_VARIABLE_SIGNATURE],
                parent=scope.qualified_name,
            )
        )

    def _imports(self, node: Node, scope: _Scope) -> None:
        module = ""
        level = 0
        if node.type == "future_import_statement":
            module = "__future__"
        elif node.type == "import_from_statement":
            module_node = node.child_by_field_name("module_name")
            if module_node is not None:
                module, level = _import_source(module_node)

        is_from = node.type != "import_statement"
        line = _start_line(node)

        for child in node.named_children:
            if child.type == "wildcard_import":
                self._import(module, "*", None, level, line, scope)
        for name_node in node.children_by_field_name("name"):
            alias: str | None = None
            if name_node.type == "aliased_import":
                alias_node = name_node.child_by_field_name("alias")
                alias = _text(alias_node) if alias_node is not None else None
                inner = name_node.child_by_field_name("name")
                if inner is None:
                    continue
                name_node = inner
            name = _text(name_node)
            if is_from:
                self._import(module, name, alias, level, line, scope)
            else:
                self._import(name, None, alias, 0, line, scope)

    def _import(
        self, module: str, name: str | None, alias: str | None, level: int, line: int, scope: _Scope
    ) -> None:
        self._parsed.imports.append(
            ParsedImport(
                module=module,
                name=name,
                alias=alias,
                level=level,
                line=line,
                scope=scope.qualified_name,
            )
        )

    def _reference(self, kind: ReferenceKind, target: str, node: Node, source: str) -> None:
        self._parsed.references.append(
            ParsedReference(kind=kind, target=target, line=_start_line(node), source=source)
        )


def _text(node: Node) -> str:
    return (node.text or b"").decode("utf-8", errors="replace")


def _start_line(node: Node) -> int:
    return node.start_point[0] + 1


def _end_line(node: Node) -> int:
    return node.end_point[0] + 1


def _signature(node: Node) -> str:
    """`def f(a, b) -> int` or `class C(Base)`: the header without colon and body."""
    end = node.end_byte
    body = node.child_by_field_name("body")
    for child in node.children:
        if child.type == ":" and (body is None or child.end_byte <= body.start_byte):
            end = child.start_byte
    header = (node.text or b"")[: end - node.start_byte].decode("utf-8", errors="replace")
    # A signature spread over several lines reads as one: `f( a, b, )` -> `f(a, b)`.
    header = " ".join(header.split())
    return re.sub(r",?\s+\)", ")", re.sub(r"\(\s+", "(", header))


def _docstring(body: Node | None) -> str | None:
    if body is None:
        return None
    first = next((child for child in body.named_children if child.type != "comment"), None)
    if first is None or first.type != "expression_statement" or not first.named_children:
        return None
    string = first.named_children[0]
    if string.type != "string":
        return None
    prefix = next((_text(c) for c in string.children if c.type == "string_start"), "")
    if any(flag in prefix.lower() for flag in "fb"):
        return None
    content = "".join(_text(c) for c in string.children if c.type == "string_content")
    return inspect.cleandoc(content) or None


def _annotated(annotation: Node | None) -> list[str]:
    """The types an annotation names: UNKNOWN where there is none or it cannot be
    read, and nothing where it says the value is None."""
    if annotation is None:
        return [UNKNOWN]
    written = _text(annotation).strip()
    if written.strip("\"'") == "None":
        return []
    return type_names(written) or [UNKNOWN]


def _worth_keeping(parsed: ParsedFile, module: str) -> list[ParsedBinding]:
    """Each thing said about a name once, where it is first said.

    That a name holds something unreadable is kept only where it matters: beside
    a type that could be read, and where a local name hides one of the module's,
    which would otherwise be taken for it.
    """
    readable = {(b.scope, b.name) for b in parsed.bindings if b.type != UNKNOWN}
    of_module = {s.name for s in parsed.symbols if s.parent == module}
    of_module |= {
        i.alias or i.name or i.module.split(".")[0] for i in parsed.imports if i.scope == module
    }
    kept: dict[tuple[str, str, str], ParsedBinding] = {}
    for binding in sorted(parsed.bindings, key=lambda b: b.line):
        hides = binding.scope != module and binding.name in of_module
        if (binding.scope, binding.name) in readable or hides:
            kept.setdefault((binding.scope, binding.name, binding.type), binding)
    return list(kept.values())


def _dotted_name(node: Node) -> str | None:
    """`a.b.c` when the node is a plain chain of names, otherwise None."""
    parts: list[str] = []
    current: Node | None = node
    while current is not None and current.type == "attribute":
        attribute = current.child_by_field_name("attribute")
        if attribute is None:
            return None
        parts.append(_text(attribute))
        current = current.child_by_field_name("object")
    if current is None or current.type != "identifier":
        return None
    parts.append(_text(current))
    return ".".join(reversed(parts))


def _callee_text(node: Node) -> str | None:
    dotted = _dotted_name(node)
    if dotted is not None:
        return dotted
    if node.type != "attribute":
        return None  # subscripts, lambdas, calls returning callables: nothing nameable

    # A chain hanging off some expression: keep the attribute path, mark the receiver.
    parts: list[str] = []
    current: Node | None = node
    while current is not None and current.type == "attribute":
        attribute = current.child_by_field_name("attribute")
        if attribute is None:
            return None
        parts.append(_text(attribute))
        current = current.child_by_field_name("object")
    receiver = "?"
    if current is not None and current.type == "call":
        function = current.child_by_field_name("function")
        if function is not None and function.type == "identifier" and _text(function) == "super":
            receiver = "super()"
    return ".".join([receiver, *reversed(parts)])


def _import_source(node: Node) -> tuple[str, int]:
    """Module path and relative level of the `from X` part of an import."""
    if node.type != "relative_import":
        return _text(node), 0
    module = ""
    level = 0
    for child in node.named_children:
        if child.type == "import_prefix":
            level = _text(child).count(".")
        elif child.type == "dotted_name":
            module = _text(child)
    return module, level
