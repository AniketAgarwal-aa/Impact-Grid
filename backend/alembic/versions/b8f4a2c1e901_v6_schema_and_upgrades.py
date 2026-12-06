"""v6_schema_and_upgrades

Revision ID: b8f4a2c1e901
Revises: 7d9fccdc88d2
Create Date: 2026-12-05 22:00:00.000000

Idempotent migration supporting both clean initialization and non-destructive
upgrades of legacy ImpactSensei v5.x SQLite/PostgreSQL databases.
"""
from typing import Sequence, Union

from alembic import op
from sqlalchemy import inspect

from app.database import Base, ensure_additive_schema
import app.models  # noqa: F401

revision: str = "b8f4a2c1e901"
down_revision: Union[str, None] = "7d9fccdc88d2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind, checkfirst=True)
    ensure_additive_schema(bind)


def downgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)
    for table_name in ("ml_model_artifacts", "repository_snapshots", "repository_connections", "actual_outcomes"):
        if insp.has_table(table_name):
            op.drop_table(table_name)
