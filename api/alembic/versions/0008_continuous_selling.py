"""continuous selling: product pre-order flags, «notify me when back in stock» reminders

Revision ID: 0008_continuous_selling
Revises: 0007_connector_oauth
Create Date: 2026-12-02 10:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008_continuous_selling"
down_revision: str | None = "0007_connector_oauth"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "products",
        sa.Column(
            "preorder_enabled",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
            comment="Món giữ sẵn hết hàng, không có đợt mở → khách vẫn đặt trước được",
        ),
    )
    op.add_column(
        "products",
        sa.Column(
            "preorder_lead_days",
            sa.Integer(),
            nullable=True,
            comment="Đặt trước: giao trong khoảng N ngày (null = cài đặt orders.preorder_default_lead_days)",
        ),
    )
    op.create_table(
        "restock_reminders",
        sa.Column("product_id", sa.UUID(), nullable=False),
        sa.Column("contact", sa.String(length=200), nullable=False, comment="SĐT hoặc Zalo khách để lại"),
        sa.Column(
            "contact_key", sa.String(length=64), nullable=False, comment="Băm liên hệ đã chuẩn hoá (chống trùng)"
        ),
        sa.Column("channel", sa.String(length=20), server_default="zalo", nullable=False),
        sa.Column("notified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["product_id"], ["products.id"], name=op.f("fk_restock_reminders_product_id_products"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_restock_reminders")),
        sa.UniqueConstraint("product_id", "contact_key", name="uq_restock_reminders_contact"),
    )
    op.create_index(op.f("ix_restock_reminders_created_at"), "restock_reminders", ["created_at"], unique=False)
    op.create_index(op.f("ix_restock_reminders_product_id"), "restock_reminders", ["product_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_restock_reminders_product_id"), table_name="restock_reminders")
    op.drop_index(op.f("ix_restock_reminders_created_at"), table_name="restock_reminders")
    op.drop_table("restock_reminders")
    op.drop_column("products", "preorder_lead_days")
    op.drop_column("products", "preorder_enabled")
