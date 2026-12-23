"""Turn imports and references, recorded as written, into edges between symbols.

The parser stores what the source says: `from .pricing import calculate_price`,
a call to `self.audit`, a base class `BaseService`. This module works out which
symbol each of those names, following Python's rules: local scopes, then the
module, then imports (through re-exports and star imports), and for `self.x`
the class and its base classes.

A call on a value, `client.send()`, is followed through the type of the value
where the code says what that is: an annotation, `client = Client()`, `with
Client() as client`, an attribute assigned in the class. The edge then goes to
the method of that class, or of the base class that defines it.

Where a subclass has its own version of that method, an edge of confidence
`override` says the call may run that one instead.

What is left is a call on a value whose type nothing states, `obj.save()`.
Those are matched by method name alone, only when one method has that name or
the receiver is named after the class, and marked with the lowest confidence.
Code outside the tests is never
matched to a method defined in a test. At run time a library does call into
the stand-in objects its tests hand it, but it does not depend on them: no
change to a test can break it. On httpx this removed 50 guessed edges, 26 of
them plainly wrong and 24 such calls into test stand-ins.

Resolution works on plain rows and returns plain edges, so it needs no database.
"""

from collections import defaultdict
from collections.abc import Sequence

from codesearch.graph.model import (
    BindingRow,
    Confidence,
    EdgeKind,
    FileRow,
    ImportRow,
    ReferenceRow,
    ResolvedEdge,
    SymbolRow,
    is_test_path,
)

_DEFINITIONS = {"class", "function", "method"}
_EDGE_KINDS = {"call": EdgeKind.CALL, "inherit": EdgeKind.INHERIT, "decorator": EdgeKind.DECORATE}
# Re-export chains and inheritance chains are followed at most this far.
_MAX_DEPTH = 8
# A method name shared by more definitions than this is not guessed at whatever the
# receiver is called.
MAX_NAME_CANDIDATES = 5
# A value declared as one of these is no instance of anything the repository defines.
_BUILTIN_TYPES = frozenset(
    {"str", "bytes", "bytearray", "int", "float", "bool", "complex", "list", "dict", "set"}
    | {"frozenset", "tuple", "range", "memoryview"}
    | {"List", "Dict", "Set", "FrozenSet", "Tuple"}
    | {"Generator", "AsyncGenerator", "Coroutine"}
)
# Modules the same types may be named through (`typing.List`, `builtins.str`).
_TYPING_MODULES = frozenset({"typing", "t", "builtins", "typing_extensions", "collections"})
# Packages whose types say what a value can do, not what it is: any class may be
# an Iterable or a Mapping without inheriting from one.
_STRUCTURAL = frozenset({"typing", "typing_extensions", "collections", "abc", "numbers"})
# How the parser marks a type that is the result of calling what is named.
_CALLED = "()"
# How often the types of a name assigned from itself (`url = url.join(other)`)
# are worked out again with what the last round found.
_ROUNDS = 3
# The name a function's return annotation is recorded under.
_RETURN = "return"
# `text.encode()` or `items.append(x)` on an unknown receiver is almost always the
# built-in type's method, not a method of the repository that happens to share the name.
_BUILTIN_METHODS = frozenset(
    name
    for builtin in (str, bytes, list, dict, set, frozenset, tuple, int, float, object)
    for name in dir(builtin)
)


# Stands for an instance of a class defined outside the repository.
_FOREIGN = SymbolRow(
    id=-1,
    file_id=-1,
    kind="foreign",
    name="",
    qualified_name="",
    parent=None,
    start_line=0,
    end_line=0,
)


def resolve(
    files: Sequence[FileRow],
    symbols: Sequence[SymbolRow],
    imports: Sequence[ImportRow],
    references: Sequence[ReferenceRow],
    bindings: Sequence[BindingRow] = (),
) -> list[ResolvedEdge]:
    return _Resolver(files, symbols, imports, bindings).edges(imports, references)


def _plain(name: str) -> str:
    """A name without case or underscores: `_async_client` and `AsyncClient` alike."""
    return "".join(character for character in name.lower() if character.isalnum())


def _is_package(path: str) -> bool:
    return path == "__init__.py" or path.endswith("/__init__.py")


class _Resolver:
    def __init__(
        self,
        files: Sequence[FileRow],
        symbols: Sequence[SymbolRow],
        imports: Sequence[ImportRow],
        bindings: Sequence[BindingRow] = (),
    ) -> None:
        self._files = {file.id: file for file in files}
        self._test_files = {file.id for file in files if is_test_path(file.path)}
        self._modules: dict[str, SymbolRow] = {}
        # (file, qualified name) -> symbols; several when a name is defined twice.
        self._symbols: dict[tuple[int, str], list[SymbolRow]] = defaultdict(list)
        # (file, parent qualified name) -> member name -> symbols
        self._members: dict[tuple[int, str], dict[str, list[SymbolRow]]] = defaultdict(
            lambda: defaultdict(list)
        )
        self._methods_by_name: dict[str, list[SymbolRow]] = defaultdict(list)
        self._classes = [symbol for symbol in symbols if symbol.kind == "class"]
        for symbol in symbols:
            self._symbols[(symbol.file_id, symbol.qualified_name)].append(symbol)
            if symbol.kind == "module":
                self._modules.setdefault(symbol.qualified_name, symbol)
            if symbol.parent is not None:
                self._members[(symbol.file_id, symbol.parent)][symbol.name].append(symbol)
            if symbol.kind == "method":
                self._methods_by_name[symbol.name].append(symbol)

        # (file, scope) -> local name -> the import that binds it
        self._bindings: dict[tuple[int, str], dict[str, ImportRow]] = defaultdict(dict)
        self._star_imports: dict[int, list[ImportRow]] = defaultdict(list)
        for row in imports:
            if row.name == "*":
                self._star_imports[row.file_id].append(row)
            else:
                local = row.alias or row.name or row.module.split(".")[0]
                self._bindings[(row.file_id, row.scope)][local] = row

        # (file, scope) -> name -> what the code says it holds; several rows when it
        # may be one of a few types.
        self._types: dict[tuple[int, str], dict[str, list[BindingRow]]] = defaultdict(
            lambda: defaultdict(list)
        )
        for binding in bindings:
            self._types[(binding.file_id, binding.scope)][binding.name].append(binding)

        self._base_references: dict[tuple[int, str], list[ReferenceRow]] = defaultdict(list)
        self._bases_cache: dict[int, list[SymbolRow]] = {}
        # class -> the classes that name it as a base; filled when first asked for.
        self._children: dict[int, list[SymbolRow]] | None = None
        # Every part of every module name: what an import may mean inside the repository.
        self._package_names = {part for name in self._modules for part in name.split(".")}
        self._inherited: set[str] | None = None
        # Names whose types are being worked out, with what is known of them so far.
        self._resolving: dict[tuple[int, str, str], list[SymbolRow]] = {}
        self._reentered: set[tuple[int, str, str]] = set()
        self._subclasses_cache: dict[int, list[SymbolRow]] = {}
        self._overrides_cache: dict[tuple[int, str, bool], list[SymbolRow]] = {}

    def edges(
        self, imports: Sequence[ImportRow], references: Sequence[ReferenceRow]
    ) -> list[ResolvedEdge]:
        for reference in references:
            if reference.kind == "inherit":
                self._base_references[(reference.file_id, reference.source)].append(reference)

        found: dict[tuple[int, int, EdgeKind, int], ResolvedEdge] = {}

        def emit(
            source: SymbolRow,
            target: SymbolRow,
            kind: EdgeKind,
            confidence: Confidence,
            file_id: int,
            line: int,
        ) -> None:
            if source.id == target.id:  # recursion: not a dependency on something else
                return
            key = (source.id, target.id, kind, line)
            known = found.get(key)
            if known is None or confidence.rank > known.confidence.rank:
                found[key] = ResolvedEdge(source.id, target.id, kind, confidence, file_id, line)

        for row in imports:
            source = self._symbol_at(row.file_id, row.scope, row.line)
            target = self._imported(row)
            if source is not None and target is not None:
                emit(source, target, EdgeKind.IMPORT, Confidence.IMPORT, row.file_id, row.line)

        for reference in references:
            source = self._symbol_at(reference.file_id, reference.source, reference.line)
            if source is None:
                continue
            kind = _EDGE_KINDS[reference.kind]
            parts = reference.target.split(".")
            target, consumed = self._follow(reference.file_id, reference.source, parts)

            if kind == EdgeKind.CALL and len(parts) == 2 and parts[0] in ("self", "cls"):
                # `self.render()` runs the subclass's own render when self is one.
                cls = self._enclosing_class(reference.file_id, reference.source)
                overrides = self._overrides(cls, parts[1], reference.file_id) if cls else []
                for method in overrides:
                    emit(
                        source,
                        method,
                        kind,
                        Confidence.OVERRIDE,
                        reference.file_id,
                        reference.line,
                    )
                if overrides and consumed != len(parts):
                    continue  # the class leaves the method to its subclasses

            if target is not None and consumed == len(parts):
                confidence = self._confidence(reference.file_id, target)
                emit(source, target, kind, confidence, reference.file_id, reference.line)
                if kind == EdgeKind.CALL and target.kind == "class":
                    # Creating an instance runs the constructor, wherever it is defined.
                    constructor = self._class_member(target, "__init__", {target.id})
                    if constructor is not None:
                        emit(
                            source,
                            constructor,
                            kind,
                            confidence,
                            reference.file_id,
                            reference.line,
                        )
                continue

            own_class_only = parts[0] in ("self", "cls") and consumed == 1
            if target is not None and target.kind != "module" and not own_class_only:
                # `config.SECRET_KEY.encode()`: the call is on something we cannot
                # type, but it plainly depends on SECRET_KEY.
                confidence = self._confidence(reference.file_id, target)
                emit(source, target, EdgeKind.USE, confidence, reference.file_id, reference.line)
            if len(parts) > 1 and kind != EdgeKind.INHERIT:
                known, methods, overrides = self._through_types(
                    reference.file_id, reference.source, parts
                )
                for method in methods:
                    confidence = self._confidence(reference.file_id, method)
                    emit(source, method, kind, confidence, reference.file_id, reference.line)
                for method in overrides:
                    emit(
                        source,
                        method,
                        kind,
                        Confidence.OVERRIDE,
                        reference.file_id,
                        reference.line,
                    )
                if known:
                    # Everything the receiver may be is stated, so these are the calls
                    # it makes; if none of them is here, it makes none we hold.
                    continue
            if len(parts) > 1 and not self._into_another_package(
                reference.file_id, reference.source, parts
            ):
                for candidate in self._by_method_name(parts[-1], parts[-2], reference.file_id):
                    emit(
                        source,
                        candidate,
                        kind,
                        Confidence.NAME,
                        reference.file_id,
                        reference.line,
                    )

        return list(found.values())

    # --- looking things up -----------------------------------------------------

    @staticmethod
    def _pick(candidates: Sequence[SymbolRow]) -> SymbolRow:
        """Of several definitions of one name, the one in effect: a definition
        rather than a variable, and the last one written."""
        return max(candidates, key=lambda s: (s.kind in _DEFINITIONS, s.start_line))

    def _confidence(self, file_id: int, target: SymbolRow) -> Confidence:
        return Confidence.EXACT if target.file_id == file_id else Confidence.IMPORT

    def _symbol_at(self, file_id: int, qualified_name: str, line: int) -> SymbolRow | None:
        candidates = self._symbols.get((file_id, qualified_name))
        if not candidates:
            return None
        containing = [s for s in candidates if s.start_line <= line <= s.end_line]
        return (containing or candidates)[0]

    def _by_method_name(self, name: str, receiver: str, called_in: int) -> list[SymbolRow]:
        """The method a call on a value of unknown type most likely means.

        A name only one method has is that method. Of several, it is the one
        whose class the receiver is named after: `response.read()` reads a
        Response. Where the receiver's name says nothing no guess is made.
        Measured against what ran in two projects, a guess among several methods
        was right about one time in three, and the guesses kept by this rule at
        least nine times in ten.
        """
        if name in _BUILTIN_METHODS:
            return []
        candidates = self._methods_by_name.get(name, [])
        if called_in not in self._test_files:
            # A test can call anything; the code under test cannot call a test.
            candidates = [c for c in candidates if c.file_id not in self._test_files]
        if len(candidates) <= 1 or len(candidates) > MAX_NAME_CANDIDATES:
            return candidates if len(candidates) == 1 else []
        said = _plain(receiver)
        of_class = [(c, _plain((c.parent or "").rsplit(".", 1)[-1])) for c in candidates]
        named = [c for c, cls in of_class if cls == said]
        if not named and len(said) > 2:
            # `editor.create_model()`: a SchemaEditor, by the look of it.
            named = [c for c, cls in of_class if cls.endswith(said)]
        return named

    # --- the type of a value ---------------------------------------------------

    def _type_of(self, binding: BindingRow, depth: int) -> tuple[bool, list[SymbolRow]]:
        """The classes a written type stands for, read where it was written.

        The flag says whether the type is known at all. A built-in type is known
        and is no class of the repository; a type alias or a type variable could
        be anything and is not known.
        """
        called = binding.type.endswith(_CALLED)
        parts = binding.type.removesuffix(_CALLED).split(".")
        target, consumed = self._follow(binding.file_id, binding.scope, parts)
        if target is not None and consumed == len(parts):
            if target.kind == "class":
                return True, [target]
            if called and target.kind in ("function", "method") and depth < _MAX_DEPTH:
                # `value = make()`: whatever `make` is declared to return.
                return self._types_named(target.file_id, target.qualified_name, _RETURN, depth + 1)
            return False, []
        if parts[-1] in _BUILTIN_TYPES and (len(parts) == 1 or parts[0] in _TYPING_MODULES):
            return True, []
        if parts[-1] == "Self" and not called:
            cls = self._enclosing_class(binding.file_id, binding.scope)
            return cls is not None, [cls] if cls is not None else []

        package = self._foreign_package(binding.file_id, binding.scope, parts[0])
        if package is not None:
            if package in _STRUCTURAL:
                return False, []
            if called:
                # `pool = httpcore.ConnectionPool()` is exactly that. What a function
                # from elsewhere returns is anyone's guess: `copy(thing)`, `next(things)`.
                return (True, [_FOREIGN]) if parts[-1][:1].isupper() else (False, [])
            # Declared as a class from elsewhere: one of ours only if we inherit from there.
            return (False, []) if package in self._inherited_packages() else (True, [_FOREIGN])

        if called and len(parts) > 1 and depth < _MAX_DEPTH:
            # `value = client.build_request(...)`: what that method is declared to return.
            known, methods, _ = self._through_types(
                binding.file_id, binding.scope, parts, depth + 1
            )
            known = known and bool(methods)
            classes: list[SymbolRow] = []
            for method in methods:
                stated, found = self._types_named(
                    method.file_id, method.qualified_name, _RETURN, depth + 1
                )
                known = known and stated
                classes += [cls for cls in found if cls not in classes]
            return known, classes
        return False, []

    def _foreign_import(self, file_id: int, source: str, name: str) -> ImportRow | None:
        """The import that binds the name, if it is of a package the repository does not hold."""
        for position, scope in enumerate(self._scopes(file_id, source)):
            if scope.kind == "class" and position > 0:
                continue
            if name in self._members.get((file_id, scope.qualified_name), {}):
                return None
            if name in self._types.get((file_id, scope.qualified_name), {}):
                return None  # a local of the same name
            row = self._bindings.get((file_id, scope.qualified_name), {}).get(name)
            if row is not None:
                module = self._absolute_module(file_id, row.module, row.level)
                root = (module or "").split(".")[0]
                return row if root and root not in self._package_names else None
        return None

    def _foreign_package(self, file_id: int, source: str, name: str) -> str | None:
        row = self._foreign_import(file_id, source, name)
        if row is None:
            return None
        return (self._absolute_module(file_id, row.module, row.level) or "").split(".")[0]

    def _into_another_package(self, file_id: int, source: str, parts: Sequence[str]) -> bool:
        """`json.loads(...)`, `mock.patch(...)`: a call on something imported from
        outside the repository is no call to a method of the repository."""
        row = self._foreign_import(file_id, source, parts[0])
        if row is None:
            return False
        # Further along a chain only a module is sure to lead nowhere of ours:
        # `request.user.save()` on a request from elsewhere may well save our user.
        return len(parts) == 2 or row.name is None

    def _inherited_packages(self) -> set[str]:
        """Packages from outside that some class of the repository inherits from."""
        if self._inherited is None:
            self._inherited = set()
            for (file_id, class_name), references in self._base_references.items():
                defined = self._symbols.get((file_id, class_name))
                scope = (defined[0].parent if defined else None) or class_name
                for reference in references:
                    package = self._foreign_package(file_id, scope, reference.target.split(".")[0])
                    if package is not None:
                        self._inherited.add(package)
        return self._inherited

    def _types_named(
        self, file_id: int, scope: str, name: str, depth: int = 0
    ) -> tuple[bool, list[SymbolRow]]:
        """What the name is said to hold in that scope.

        The classes are those that could be read; the flag says whether that is
        all of them. `client: "Client | Any"` may be a Client, and may be anything.
        """
        key = (file_id, scope, name)
        if key in self._resolving:
            # `url = url.join(other)`: nothing more than is already known of `url`.
            self._reentered.add(key)
            return True, list(self._resolving[key])
        rows = self._types.get(key[:2], {}).get(name, [])
        classes: list[SymbolRow] = []
        self._resolving[key] = classes
        complete = False
        try:
            for _ in range(_ROUNDS):
                self._reentered.discard(key)
                before = len(classes)
                complete = bool(rows)
                for binding in rows:
                    known, found = self._type_of(binding, depth)
                    complete = complete and known
                    classes += [cls for cls in found if cls not in classes]
                if key not in self._reentered or len(classes) == before:
                    break
        finally:
            del self._resolving[key]
            self._reentered.discard(key)
        return complete, classes

    def _attribute_types(
        self, cls: SymbolRow, attribute: str, seen: set[int], depth: int = 0
    ) -> tuple[bool, list[SymbolRow]]:
        """What `instance.attribute` holds: as declared or assigned in the class, or
        what a property of that name returns; looked for in base classes too."""
        if cls is _FOREIGN:
            return False, []  # what an object from elsewhere carries may well be ours
        name = f"self.{attribute}"
        if name in self._types.get((cls.file_id, cls.qualified_name), {}):
            return self._types_named(cls.file_id, cls.qualified_name, name, depth)
        members = self._members.get((cls.file_id, cls.qualified_name), {}).get(attribute)
        if members:
            member = self._pick(members)
            if member.kind == "method":
                return self._types_named(member.file_id, member.qualified_name, _RETURN, depth)
            return False, []
        for base in self._bases(cls):
            if base.id not in seen:
                seen.add(base.id)
                known, classes = self._attribute_types(base, attribute, seen, depth)
                if known or classes:
                    return known, classes
        return False, []

    def _through_types(
        self, file_id: int, source: str, parts: Sequence[str], depth: int = 0
    ) -> tuple[bool, list[SymbolRow], list[SymbolRow]]:
        """Follow `value.attribute.method` through what the code says the types are.

        Returns whether everything the receiver may be is known, the definitions
        the last part names on what it is known to be, and those that subclasses
        have in their place. Known with nothing found means the method belongs to
        a type from outside the repository.
        """
        head = parts[0]
        known = False
        classes: list[SymbolRow] = []
        consumed = 1
        if head in ("self", "cls"):
            # `self.method()` needs no type; `self.attribute.method()` does.
            cls = self._enclosing_class(file_id, source)
            if cls is None or len(parts) < 3:
                return False, [], []
            known, classes = self._attribute_types(cls, parts[1], {cls.id}, depth)
            consumed = 2
        else:
            for position, scope in enumerate(self._scopes(file_id, source)):
                if scope.kind == "class" and position > 0:
                    continue  # as for names: a class body is not visible in its methods
                if head in self._types.get((file_id, scope.qualified_name), {}):
                    known, classes = self._types_named(file_id, scope.qualified_name, head, depth)
                    break
            else:
                # `connection.cursor()`: an object some module makes once and others import.
                variable = self._name(file_id, source, head)
                if (
                    variable is not None
                    and variable.kind == "variable"
                    and variable.parent in self._modules
                ):
                    known, classes = self._types_named(
                        variable.file_id, variable.parent, variable.name, depth
                    )

        while consumed < len(parts) - 1:
            following: list[SymbolRow] = []
            for cls in classes:
                stated, found = self._attribute_types(cls, parts[consumed], {cls.id}, depth)
                known = known and stated
                following += [f for f in found if f not in following]
            classes = following
            consumed += 1

        methods: list[SymbolRow] = []
        overrides: list[SymbolRow] = []
        for cls in classes:
            if cls is _FOREIGN:
                continue  # its methods are defined where it comes from
            method = self._class_member(cls, parts[-1], {cls.id})
            if method is not None and method not in methods:
                methods.append(method)
            if method is None and self._class_member(cls, "__getattr__", {cls.id}) is not None:
                known = False  # the class answers for names it does not define
            overrides += [
                other
                for other in self._overrides(cls, parts[-1], file_id)
                if other not in overrides
            ]
        return known, methods, [other for other in overrides if other not in methods]

    # --- what a subclass runs instead ------------------------------------------

    def _subclasses(self, cls: SymbolRow) -> list[SymbolRow]:
        """Every class that inherits from this one, however far down."""
        if self._children is None:
            self._children = defaultdict(list)
            for candidate in self._classes:
                for base in self._bases(candidate):
                    self._children[base.id].append(candidate)
        if cls.id not in self._subclasses_cache:
            found: dict[int, SymbolRow] = {}
            pending = [cls]
            while pending:
                for child in self._children.get(pending.pop().id, ()):
                    if child.id not in found and child.id != cls.id:
                        found[child.id] = child
                        pending.append(child)
            self._subclasses_cache[cls.id] = list(found.values())
        return self._subclasses_cache[cls.id]

    def _overrides(self, cls: SymbolRow, name: str, called_in: int) -> list[SymbolRow]:
        """What `instance.name()` runs when the instance is of a subclass: the
        subclass's own method, or one it gets from another of its bases."""
        from_test = called_in in self._test_files
        key = (cls.id, name, from_test)
        if key not in self._overrides_cache:
            own = self._class_member(cls, name, {cls.id})
            found: list[SymbolRow] = []
            for subclass in self._subclasses(cls):
                method = self._class_member(subclass, name, {subclass.id})
                if method is None or method.kind != "method" or method in found:
                    continue
                if own is not None and method.id == own.id:
                    continue
                if not from_test and method.file_id in self._test_files:
                    continue  # as for guesses by name: the code under test calls no test
                found.append(method)
            self._overrides_cache[key] = found
        return self._overrides_cache[key]

    def _absolute_module(self, file_id: int, module: str, level: int) -> str | None:
        """`..pkg.mod` as written in a file -> `root.pkg.mod`."""
        if level == 0:
            return module
        file = self._files[file_id]
        current = file.module_name or ""
        package = current if _is_package(file.path) else current.rpartition(".")[0]
        parts = package.split(".") if package else []
        up = level - 1
        if up > len(parts):
            return None
        return ".".join([*parts[: len(parts) - up], *([module] if module else [])])

    def _module_member(self, module_name: str, name: str, depth: int = 0) -> SymbolRow | None:
        """What `module.name` refers to: a definition there, something the module
        imports (a re-export), or a submodule."""
        if depth > _MAX_DEPTH:
            return None
        module = self._modules.get(module_name)
        if module is not None:
            members = self._members.get((module.file_id, module_name), {}).get(name)
            if members:
                return self._pick(members)
            binding = self._bindings.get((module.file_id, module_name), {}).get(name)
            if binding is not None:
                target = self._bound(binding, depth + 1)
                if target is not None:
                    return target
            for star in self._star_imports.get(module.file_id, []):
                source = self._absolute_module(star.file_id, star.module, star.level)
                if source is not None:
                    target = self._module_member(source, name, depth + 1)
                    if target is not None:
                        return target
        return self._modules.get(f"{module_name}.{name}")

    def _imported(self, row: ImportRow, depth: int = 0) -> SymbolRow | None:
        """The symbol an import statement brings in; None when it is not in the repository."""
        module = self._absolute_module(row.file_id, row.module, row.level)
        if module is None:
            return None
        if row.name is None or row.name == "*":
            return self._modules.get(module)
        return self._module_member(module, row.name, depth)

    def _bound(self, row: ImportRow, depth: int = 0) -> SymbolRow | None:
        """What the local name created by an import refers to."""
        if row.name is None and row.alias is None:
            # `import a.b` binds the name `a`, not `a.b`.
            return self._modules.get(row.module.split(".")[0])
        return self._imported(row, depth)

    def _scopes(self, file_id: int, qualified_name: str) -> list[SymbolRow]:
        """The symbol and its enclosing symbols, innermost first, ending at the module."""
        scopes: list[SymbolRow] = []
        current: str | None = qualified_name
        while current is not None and len(scopes) <= _MAX_DEPTH * 4:
            candidates = self._symbols.get((file_id, current))
            if not candidates:
                break
            scopes.append(candidates[0])
            current = candidates[0].parent
        return scopes

    def _enclosing_class(self, file_id: int, qualified_name: str) -> SymbolRow | None:
        return next((s for s in self._scopes(file_id, qualified_name) if s.kind == "class"), None)

    def _name(self, file_id: int, source: str, name: str) -> SymbolRow | None:
        """A bare name as seen from inside `source`: enclosing scopes, then imports."""
        for position, scope in enumerate(self._scopes(file_id, source)):
            # Names of a class body are visible to code written directly in it,
            # not to the functions it contains.
            if scope.kind == "class" and position > 0:
                continue
            members = self._members.get((file_id, scope.qualified_name), {}).get(name)
            if members:
                return self._pick(members)
            if scope.kind != "module" and name in self._types.get(
                (file_id, scope.qualified_name), {}
            ):
                # A parameter or a local variable: it hides whatever the module
                # calls by that name, and is nothing the index holds.
                return None
            binding = self._bindings.get((file_id, scope.qualified_name), {}).get(name)
            if binding is not None:
                return self._bound(binding)
        for star in self._star_imports.get(file_id, []):
            module = self._absolute_module(star.file_id, star.module, star.level)
            if module is not None:
                target = self._module_member(module, name)
                if target is not None:
                    return target
        return None

    def _bases(self, cls: SymbolRow) -> list[SymbolRow]:
        if cls.id not in self._bases_cache:
            self._bases_cache[cls.id] = []  # guards against a class inheriting from itself
            bases = []
            for reference in self._base_references.get((cls.file_id, cls.qualified_name), []):
                # A base class expression is evaluated outside the class.
                scope = cls.parent or cls.qualified_name
                parts = reference.target.split(".")
                target, consumed = self._follow(cls.file_id, scope, parts)
                if target is not None and consumed == len(parts) and target.kind == "class":
                    bases.append(target)
            self._bases_cache[cls.id] = bases
        return self._bases_cache[cls.id]

    def _class_member(self, cls: SymbolRow, name: str, seen: set[int]) -> SymbolRow | None:
        """`name` as an attribute of the class: defined on it or on a base class."""
        members = self._members.get((cls.file_id, cls.qualified_name), {}).get(name)
        if members:
            return self._pick(members)
        for base in self._bases(cls):
            if base.id not in seen:
                seen.add(base.id)
                inherited = self._class_member(base, name, seen)
                if inherited is not None:
                    return inherited
        return None

    def _follow(
        self, file_id: int, source: str, parts: Sequence[str]
    ) -> tuple[SymbolRow | None, int]:
        """Resolve a dotted path as far as possible.

        Returns the last symbol reached and how many parts it accounts for; the
        path is fully resolved when that equals `len(parts)`.
        """
        head = parts[0]
        current: SymbolRow | None
        consumed = 1
        if head == "?":
            return None, 0
        if head in ("self", "cls"):
            current = self._enclosing_class(file_id, source)
        elif head == "super()":
            cls = self._enclosing_class(file_id, source)
            current = None
            if cls is not None and len(parts) > 1:
                for base in self._bases(cls):
                    current = self._class_member(base, parts[1], {cls.id, base.id})
                    if current is not None:
                        consumed = 2
                        break
        else:
            current = self._name(file_id, source, head)
        if current is None:
            return None, 0

        while consumed < len(parts):
            part = parts[consumed]
            if current.kind == "module":
                following = self._module_member(current.qualified_name, part)
            elif current.kind == "class":
                following = self._class_member(current, part, {current.id})
            else:
                following = None  # an attribute of a value whose type we do not know
            if following is None:
                break
            current = following
            consumed += 1
        return current, consumed
