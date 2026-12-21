"""day2 commerce decimal money columns and tracking metadata

Revision ID: c2d9a1e4f801
Revises: 310a1418f225
Create Date: 2026-12-21 20:42:00.000000
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "c2d9a1e4f801"
down_revision: Union[str, None] = "310a1418f225"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("order_confirmations", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("high_value_acknowledged_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch_op.alter_column(
            "total_amount",
            existing_type=sa.Float(),
            type_=sa.Numeric(precision=10, scale=2),
            existing_nullable=False,
        )

    with op.batch_alter_table("orders", schema=None) as batch_op:
        batch_op.add_column(sa.Column("delivery_address_id", sa.String(length=36), nullable=True))
        batch_op.create_foreign_key(
            "fk_orders_delivery_address_id_addresses",
            "addresses",
            ["delivery_address_id"],
            ["id"],
            ondelete="SET NULL",
        )
        for col in ("subtotal", "delivery_fee", "platform_fee", "gst", "total_amount"):
            batch_op.alter_column(
                col,
                existing_type=sa.Float(),
                type_=sa.Numeric(precision=10, scale=2),
                existing_nullable=False,
            )

    with op.batch_alter_table("order_status_events", schema=None) as batch_op:
        batch_op.add_column(sa.Column("previous_status", sa.String(length=24), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("order_status_events", schema=None) as batch_op:
        batch_op.drop_column("previous_status")

    with op.batch_alter_table("orders", schema=None) as batch_op:
        for col in ("subtotal", "delivery_fee", "platform_fee", "gst", "total_amount"):
            batch_op.alter_column(
                col,
                existing_type=sa.Numeric(precision=10, scale=2),
                type_=sa.Float(),
                existing_nullable=False,
            )
        batch_op.drop_constraint("fk_orders_delivery_address_id_addresses", type_="foreignkey")
        batch_op.drop_column("delivery_address_id")

    with op.batch_alter_table("order_confirmations", schema=None) as batch_op:
        batch_op.alter_column(
            "total_amount",
            existing_type=sa.Numeric(precision=10, scale=2),
            type_=sa.Float(),
            existing_nullable=False,
        )
        batch_op.drop_column("high_value_acknowledged_at")
