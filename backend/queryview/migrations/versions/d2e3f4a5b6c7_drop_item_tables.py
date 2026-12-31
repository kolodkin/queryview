"""drop dashboards, hooks and scripts: they are files in the workspace's folder

Revision ID: d2e3f4a5b6c7
Revises: c1d2e3f4a5b6
Create Date: 2026-12-28

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision: str = "d2e3f4a5b6c7"
down_revision: str | None = "c1d2e3f4a5b6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TEXT = sqlmodel.sql.sqltypes.AutoString


def upgrade() -> None:
    for name in ("dashboards", "hooks", "scripts"):
        op.drop_table(name)


def _item_table(name: str, *columns: sa.Column) -> None:
    op.create_table(
        name,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", _TEXT(), nullable=False),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        *columns,
        sa.Column("updated_at", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("workspace_id", "name", name=f"uq_{name}_ws_name"),
    )
    op.create_index(f"ix_{name}_name", name, ["name"])


def downgrade() -> None:
    """The tables come back empty: their rows are not kept."""
    _item_table(
        "dashboards",
        sa.Column("html", _TEXT(), nullable=False),
        sa.Column("queries", _TEXT(), nullable=False),
        sa.Column("params", _TEXT(), nullable=False, server_default="[]"),
        sa.Column("commit_sha", _TEXT(), nullable=True),
    )
    _item_table(
        "hooks",
        sa.Column("script", _TEXT(), nullable=False),
        sa.Column("every", sa.Integer(), nullable=False),
        sa.Column("env", _TEXT(), nullable=False, server_default="[]"),
    )
    _item_table("scripts", sa.Column("sql", _TEXT(), nullable=False))
