"""One parser per language. Adding a language means adding an entry here."""

from collections.abc import Callable

from codesearch.parsing import python
from codesearch.parsing.model import ParsedFile

# (source bytes, repository-relative path, module name) -> parsed file
Parse = Callable[[bytes, str, str], ParsedFile]

PARSERS: dict[str, Parse] = {
    python.LANGUAGE: python.parse_python,
}
