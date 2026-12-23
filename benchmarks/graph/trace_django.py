"""Run some of Django's own tests with the call tracer on.

Django has its own test runner, not pytest, so the plugin cannot be loaded the
usual way. Importing it is enough to start it; it writes the trace on exit.

    TRACE_CALLS_ROOT=<django checkout> TRACE_CALLS_OUT=<file.json> \
        PYTHONPATH=<django checkout>;<this directory> \
        python trace_django.py <test labels...>

Run from the checkout's `tests` directory, in an environment that has Django's
dependencies (asgiref, sqlparse, tzdata) but not Django itself: the checkout is
what must run, since that is what the index holds.
"""

import os
import runpy
import sys

import trace_calls  # noqa: F401  (starts tracing when imported)

tests = os.path.join(os.environ["TRACE_CALLS_ROOT"], "tests")
os.chdir(tests)
sys.path.insert(0, tests)
# One process: a trace is of the process it runs in.
sys.argv = ["runtests.py", "--parallel", "1", "--verbosity", "1", *sys.argv[1:]]
runpy.run_path(os.path.join(tests, "runtests.py"), run_name="__main__")
