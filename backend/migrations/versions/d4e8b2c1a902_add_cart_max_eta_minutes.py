"""add cart max_eta_minutes column

Revision ID: d4e8b2c1a902
Revises: c2d9a1e4f801
Create Date: 2026-12-22 01:45:00.000000
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d4e8b2c1a902"
down_revision: Union[str, None] = "c2d9a1e4f801"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("carts", sa.Column("max_eta_minutes", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("carts", "max_eta_minutes")
