"""Create initial procurement schema inside an isolated tenant database.

Revision ID: 20261229_0001
Revises:
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "20261229_0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "import_batches",
        sa.Column("batch_id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("import_type", sa.String(length=32), nullable=False),
        sa.Column("source_filename", sa.String(length=255), nullable=False),
        sa.Column("content_sha256", sa.String(length=64), nullable=False),
        sa.Column("row_counts", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("created_by", sa.String(length=128), nullable=False),
        sa.PrimaryKeyConstraint("batch_id"),
        sa.UniqueConstraint("tenant_id", "batch_id", name="uq_import_batch_tenant_batch"),
        sa.UniqueConstraint(
            "tenant_id", "import_type", "content_sha256",
            name="uq_import_batch_tenant_type_fingerprint",
        ),
    )

    op.create_table(
        "suppliers",
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("supplier_id", sa.String(length=100), nullable=False),
        sa.Column("supplier_name", sa.String(length=255), nullable=False),
        sa.Column("country", sa.String(length=128), nullable=True),
        sa.Column("state", sa.String(length=128), nullable=True),
        sa.Column("district", sa.String(length=128), nullable=True),
        sa.Column("city", sa.String(length=128), nullable=True),
        sa.Column("latitude", sa.Numeric(10, 7), nullable=True),
        sa.Column("longitude", sa.Numeric(10, 7), nullable=True),
        sa.Column("last_import_batch_id", sa.String(length=36), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "last_import_batch_id"],
            ["import_batches.tenant_id", "import_batches.batch_id"],
            name="fk_suppliers_last_import_batch",
        ),
        sa.PrimaryKeyConstraint("tenant_id", "supplier_id"),
    )

    op.create_table(
        "purchase_orders",
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("purchase_order_id", sa.String(length=100), nullable=False),
        sa.Column("po_line_id", sa.String(length=100), nullable=False),
        sa.Column("supplier_id", sa.String(length=100), nullable=False),
        sa.Column("category", sa.String(length=128), nullable=False),
        sa.Column("product", sa.String(length=128), nullable=False),
        sa.Column("order_date", sa.Date(), nullable=False),
        sa.Column("promised_delivery_date", sa.Date(), nullable=False),
        sa.Column("quantity_ordered", sa.Numeric(18, 4), nullable=False),
        sa.Column("unit_price", sa.Numeric(18, 4), nullable=False),
        sa.Column("currency", sa.String(length=8), nullable=False),
        sa.Column("unit", sa.String(length=32), nullable=False),
        sa.Column("last_import_batch_id", sa.String(length=36), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "supplier_id"],
            ["suppliers.tenant_id", "suppliers.supplier_id"],
            name="fk_purchase_orders_supplier",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "last_import_batch_id"],
            ["import_batches.tenant_id", "import_batches.batch_id"],
            name="fk_purchase_orders_last_import_batch",
        ),
        sa.PrimaryKeyConstraint("tenant_id", "purchase_order_id", "po_line_id"),
    )

    op.create_table(
        "goods_receipts",
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("receipt_id", sa.String(length=100), nullable=False),
        sa.Column("purchase_order_id", sa.String(length=100), nullable=False),
        sa.Column("po_line_id", sa.String(length=100), nullable=False),
        sa.Column("receipt_date", sa.Date(), nullable=False),
        sa.Column("quantity_received", sa.Numeric(18, 4), nullable=False),
        sa.Column("last_import_batch_id", sa.String(length=36), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "purchase_order_id", "po_line_id"],
            ["purchase_orders.tenant_id", "purchase_orders.purchase_order_id", "purchase_orders.po_line_id"],
            name="fk_goods_receipts_purchase_order_line",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "last_import_batch_id"],
            ["import_batches.tenant_id", "import_batches.batch_id"],
            name="fk_goods_receipts_last_import_batch",
        ),
        sa.PrimaryKeyConstraint("tenant_id", "receipt_id"),
    )

    op.create_table(
        "quality_inspections",
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("inspection_id", sa.String(length=100), nullable=False),
        sa.Column("receipt_id", sa.String(length=100), nullable=False),
        sa.Column("inspection_date", sa.Date(), nullable=False),
        sa.Column("quantity_inspected", sa.Numeric(18, 4), nullable=False),
        sa.Column("quantity_accepted", sa.Numeric(18, 4), nullable=False),
        sa.Column("quantity_rejected", sa.Numeric(18, 4), nullable=False),
        sa.Column("grade", sa.String(length=64), nullable=True),
        sa.Column("defect_notes", sa.Text(), nullable=True),
        sa.Column("last_import_batch_id", sa.String(length=36), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "receipt_id"],
            ["goods_receipts.tenant_id", "goods_receipts.receipt_id"],
            name="fk_quality_inspections_goods_receipt",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "last_import_batch_id"],
            ["import_batches.tenant_id", "import_batches.batch_id"],
            name="fk_quality_inspections_last_import_batch",
        ),
        sa.PrimaryKeyConstraint("tenant_id", "inspection_id"),
    )

    op.create_table(
        "market_price_observations",
        sa.Column("observation_id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("batch_id", sa.String(length=36), nullable=False),
        sa.Column("arrival_date", sa.Date(), nullable=False),
        sa.Column("state", sa.String(length=128), nullable=False),
        sa.Column("district", sa.String(length=128), nullable=False),
        sa.Column("market", sa.String(length=128), nullable=False),
        sa.Column("commodity", sa.String(length=128), nullable=False),
        sa.Column("variety", sa.String(length=128), nullable=False),
        sa.Column("min_price", sa.Numeric(18, 4), nullable=False),
        sa.Column("modal_price", sa.Numeric(18, 4), nullable=False),
        sa.Column("max_price", sa.Numeric(18, 4), nullable=False),
        sa.Column("price_unit", sa.String(length=64), nullable=False),
        sa.Column("data_source", sa.String(length=128), nullable=False),
        sa.Column("source_granularity", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "batch_id"],
            ["import_batches.tenant_id", "import_batches.batch_id"],
            name="fk_market_prices_import_batch",
        ),
        sa.PrimaryKeyConstraint("observation_id"),
    )
    op.create_index(
        "ix_market_prices_tenant_date_commodity",
        "market_price_observations",
        ["tenant_id", "arrival_date", "commodity"],
        unique=False,
    )

    op.create_table(
        "audit_events",
        sa.Column("event_id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("batch_id", sa.String(length=36), nullable=True),
        sa.Column("actor_id", sa.String(length=128), nullable=False),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("entity_type", sa.String(length=64), nullable=False),
        sa.Column("entity_key", sa.String(length=255), nullable=False),
        sa.Column("event_data", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "batch_id"],
            ["import_batches.tenant_id", "import_batches.batch_id"],
            name="fk_audit_events_import_batch",
        ),
        sa.PrimaryKeyConstraint("event_id"),
    )
    op.create_index(
        "ix_audit_events_tenant_created",
        "audit_events",
        ["tenant_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_audit_events_tenant_created", table_name="audit_events")
    op.drop_table("audit_events")
    op.drop_index("ix_market_prices_tenant_date_commodity", table_name="market_price_observations")
    op.drop_table("market_price_observations")
    op.drop_table("quality_inspections")
    op.drop_table("goods_receipts")
    op.drop_table("purchase_orders")
    op.drop_table("suppliers")
    op.drop_table("import_batches")
