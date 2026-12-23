"""indexes that only a large repository shows to be missing

Found by indexing Django (59,000 symbols, 174,000 edges):

- Deleting a symbol or a file deletes its edges (ON DELETE CASCADE), and Postgres
  looks those up by that one column. The edges had indexes that begin with
  repo_id, which do not serve such a lookup, so every deleted symbol read the
  whole table twice: 4.6 s to delete 38 files, 92 s to delete the repository.
  With these indexes, 0.07 s and 1.2 s.
- Symbol lookup matches the qualified name too (`Client.send`, `httpx.get`), and
  without an index on it read every symbol: 108 ms, against 8 ms with one.

Revision ID: 0005
Revises: 0004
Create Date: 2026-10-05
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index("ix_edges_source_symbol_id", "edges", ["source_symbol_id"])
    op.create_index("ix_edges_target_symbol_id", "edges", ["target_symbol_id"])
    op.create_index("ix_edges_file_id", "edges", ["file_id"])
    op.create_index(
        "ix_symbols_qualified_name_trgm",
        "symbols",
        ["qualified_name"],
        postgresql_using="gin",
        postgresql_ops={"qualified_name": "gin_trgm_ops"},
    )


def downgrade() -> None:
    op.drop_index("ix_symbols_qualified_name_trgm", table_name="symbols")
    op.drop_index("ix_edges_file_id", table_name="edges")
    op.drop_index("ix_edges_target_symbol_id", table_name="edges")
    op.drop_index("ix_edges_source_symbol_id", table_name="edges")
