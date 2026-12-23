"""Record which function really called which while a project's own tests run.

A pytest plugin with no dependencies, so that it can be loaded into the test
environment of the project being measured, where codesearch is not installed:

    TRACE_CALLS_ROOT=<checkout> TRACE_CALLS_OUT=<file.json> PYTHONPATH=<this directory> \
        python -m pytest -p trace_calls

Written out for `codesearch eval-graph`, which compares it with the dependency
graph built by static analysis:

- `codes`: every code object of the project that ran, as [path, first line,
  qualified name, kind], the kind being `function`, `generator` (also an async
  one), or `body` for the body of a module or a class.
- `calls`: [caller, line in the caller, callee], as indexes into `codes`, for
  every call from one of them to another.
- `lines`: for each code object, the lines of it that ran.
- `through`: [caller, line in the caller, callee, via] for a call that reached
  the callee through something else: a wrapper put around it by a decorator,
  or code outside the project (`with` entering a context manager through
  contextlib, a library invoking a callback). The caller is the nearest function
  up the stack that is the project's and is not itself nested in another
  function; `via` is what it called to get there, or -1 if that is not the
  project's code.

What it cannot see: a task started by the event loop, or anything else that
runs after the function that asked for it has returned.
"""

import atexit
import json
import os
import sys
import threading
from types import CodeType, FrameType
from typing import Any

_ROOT = os.path.realpath(os.environ.get("TRACE_CALLS_ROOT", os.getcwd())) + os.sep
_ROOT_FOLDED = os.path.normcase(_ROOT)
_OUT = os.environ.get("TRACE_CALLS_OUT", "calls.json")
# Set on a function's code object, and not on the body of a module or a class.
_CO_NEWLOCALS = 0x2
# A generator function, plain or async: calling it runs nothing; the code runs
# when something iterates over the result, and that is what gets recorded.
_CO_GENERATOR = 0x20 | 0x200

# How far up the stack the one behind an indirect call is looked for.
_MAX_UP = 12

_index_of: dict[CodeType, int | None] = {}
_codes: list[tuple[str, int, str, str]] = []
# For each code object, whether it is defined inside a function: what a
# decorator's wrapper is, and any other function made at run time.
_nested: list[bool] = []
_calls: set[tuple[int, int, int]] = set()
_through: set[tuple[int, int, int, int]] = set()
_lines: set[tuple[int, int]] = set()


def _kind(flags: int) -> str:
    if not flags & _CO_NEWLOCALS:
        return "body"
    return "generator" if flags & _CO_GENERATOR else "function"


def _index(code: CodeType) -> int | None:
    try:
        return _index_of[code]
    except KeyError:
        pass
    index = None
    if not code.co_filename.startswith("<"):
        path = os.path.realpath(code.co_filename)
        if os.path.normcase(path).startswith(_ROOT_FOLDED):
            index = len(_codes)
            _codes.append(
                (
                    path[len(_ROOT) :].replace(os.sep, "/"),
                    code.co_firstlineno,
                    code.co_qualname,
                    _kind(code.co_flags),
                )
            )
            _nested.append("<locals>" in code.co_qualname)
    _index_of[code] = index
    return index


def _behind(frame: FrameType, called_by: int | None, callee: int) -> None:
    """Record who caused a call made by a wrapper, or by code that is not the project's."""
    below = called_by
    up = frame.f_back
    for _ in range(_MAX_UP):
        if up is None:
            return
        above = _index(up.f_code)
        if above is not None and not _nested[above]:
            if above != callee:
                _through.add((above, up.f_lineno, callee, -1 if below is None else below))
            return
        below = above
        up = up.f_back


def _in_project(frame: FrameType, event: str, arg: Any) -> Any:
    if event == "line":
        index = _index_of[frame.f_code]
        if index is not None:
            _lines.add((index, frame.f_lineno))
    return _in_project


def _on_call(frame: FrameType, event: str, arg: Any) -> Any:
    callee = _index(frame.f_code)
    if callee is None:
        return None  # not the project's code: do not follow its lines
    caller_frame = frame.f_back
    if caller_frame is not None:
        caller = _index(caller_frame.f_code)
        if caller is not None:
            _calls.add((caller, caller_frame.f_lineno, callee))
        if caller is None or _nested[caller]:
            _behind(caller_frame, caller, callee)
    return _in_project


def _write() -> None:
    sys.settrace(None)
    threading.settrace(None)  # type: ignore[arg-type]
    lines: dict[int, list[int]] = {}
    for index, line in sorted(_lines):
        lines.setdefault(index, []).append(line)
    with open(_OUT, "w", encoding="utf-8") as out:
        json.dump(
            {
                "codes": _codes,
                "calls": sorted(_calls),
                "through": sorted(_through),
                "lines": lines,
            },
            out,
        )


def pytest_unconfigure(config: Any) -> None:
    atexit.unregister(_write)
    _write()


atexit.register(_write)
threading.settrace(_on_call)
sys.settrace(_on_call)
