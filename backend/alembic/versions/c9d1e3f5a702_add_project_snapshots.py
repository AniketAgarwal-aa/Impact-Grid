"""add_project_snapshots

Revision ID: c9d1e3f5a702
Revises: b8f4a2c1e901
Create Date: 2026-12-09 03:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
from sqlalchemy import inspect

from app.database import Base
import app.models  # noqa: F401

revision: str = "c9d1e3f5a702"
down_revision: Union[str, None] = "b8f4a2c1e901"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind, checkfirst=True)


def downgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)
    if insp.has_table("project_snapshots"):
        op.drop_table("project_snapshots")
