"""The migrations must create exactly the schema the models describe.

Checked without a database: the migration's SQL is generated in Alembic's
offline mode and compared with the DDL that SQLAlchemy derives from the models.
"""

import io
import re

from alembic import command
from alembic.config import Config
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex, CreateTable

import codesearch.db.models  # noqa: F401  (registers the tables on Base.metadata)
from codesearch.db.base import Base
from tests.support import TESTS

ALEMBIC_INI = TESTS.parent / "alembic.ini"


def normalise(statement: str) -> str:
    # Alembic writes a "-- Running upgrade ..." comment before each revision's first statement.
    statement = "\n".join(line for line in statement.splitlines() if not line.startswith("--"))
    return re.sub(r"\s+", " ", statement).strip().rstrip(";").strip()


def migration_statements() -> set[str]:
    buffer = io.StringIO()
    config = Config(ALEMBIC_INI, output_buffer=buffer)
    command.upgrade(config, "head", sql=True)
    statements = {normalise(s) for s in buffer.getvalue().split(";\n")}
    return {
        s
        for s in statements
        if s.startswith(("CREATE TABLE", "CREATE INDEX")) and "alembic_version" not in s
    }


def model_statements() -> set[str]:
    dialect = postgresql.dialect()  # type: ignore[no-untyped-call]
    statements = set()
    for table in Base.metadata.sorted_tables:
        statements.add(normalise(str(CreateTable(table).compile(dialect=dialect))))
        for index in table.indexes:
            statements.add(normalise(str(CreateIndex(index).compile(dialect=dialect))))
    return statements


def test_migrations_create_the_schema_the_models_describe() -> None:
    assert migration_statements() == model_statements()
