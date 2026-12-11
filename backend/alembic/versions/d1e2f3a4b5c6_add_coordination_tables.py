"""add_coordination_tables

Revision ID: d1e2f3a4b5c6
Revises: c9d1e3f5a702
Create Date: 2026-12-09 18:10:00.000000
"""
from typing import Sequence, Union

from alembic import op
from sqlalchemy import inspect

from app.database import Base
import app.models  # noqa: F401

revision: str = "d1e2f3a4b5c6"
down_revision: Union[str, None] = "c9d1e3f5a702"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind, checkfirst=True)


def downgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)
    for tbl in ("job_coordination_locks", "ws_tickets"):
        if insp.has_table(tbl):
            op.drop_table(tbl)
