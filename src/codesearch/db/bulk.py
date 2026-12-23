"""Insert many rows in few round trips to the database.

What a round trip costs decides how indexing a large repository goes. Measured
against Postgres in Docker Desktop, a call that inserts a list of rows takes
about 45 ms plus 0.04 ms a row: five rows or five thousand, nearly the same.
Indexing produces four short lists per file, and sending each on its own was
twelve of the thirteen minutes Django's 2,825 files took to store.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import insert
from sqlalchemy.orm import Session

from codesearch.db.base import Base

# Rows sent in one call, and rows collected before they are sent.
_BATCH = 5000

Row = Mapping[str, Any]


def insert_rows(session: Session, model: type[Base], rows: Sequence[Row]) -> None:
    """Insert the rows, a large batch at a time. Every row must have the same keys."""
    for start in range(0, len(rows), _BATCH):
        session.execute(
            # render_nulls: otherwise SQLAlchemy leaves a None out of the statement,
            # and so starts a new call wherever the set of empty columns changes.
            # For symbols (no docstring, no parent) that is at nearly every row.
            insert(model).execution_options(render_nulls=True),
            rows[start : start + _BATCH],
        )


class PendingRows:
    """Rows collected from many small lists and inserted together.

    Until `flush` the rows are not in the database: a query in the same
    transaction does not see them.
    """

    def __init__(self, session: Session) -> None:
        self._session = session
        self._pending: dict[type[Base], list[Row]] = {}

    def add(self, model: type[Base], rows: Sequence[Row]) -> None:
        pending = self._pending.setdefault(model, [])
        pending.extend(rows)
        if len(pending) >= _BATCH:
            self._write(model)

    def flush(self) -> None:
        for model in list(self._pending):
            self._write(model)

    def _write(self, model: type[Base]) -> None:
        insert_rows(self._session, model, self._pending.pop(model))
