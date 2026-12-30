from __future__ import annotations

import hashlib
import json
import os
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Mapping

import pandas as pd
from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    select,
)
from sqlalchemy.engine import Engine, URL
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from src.real_data import (
    prepare_market_price_data,
    validate_procurement_tables,
)


class ControlPlaneBase(DeclarativeBase):
    """Metadata stored only in the control-plane database."""


class TenantDataBase(DeclarativeBase):
    """Metadata installed separately into every tenant procurement database."""


# Compatibility alias for control-plane-only tests and migrations.
Base = ControlPlaneBase


class Tenant(ControlPlaneBase):
    __tablename__ = "tenants"

    tenant_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_name: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow)


class UserIdentity(ControlPlaneBase):
    __tablename__ = "user_identities"
    __table_args__ = (
        UniqueConstraint("issuer", "subject", name="uq_user_identity_issuer_subject"),
        Index("ix_user_identity_email", "email"),
    )

    identity_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    issuer: Mapped[str] = mapped_column(String(255), nullable=False)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[str] = mapped_column(String(254), nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(255))
    email_verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime)


class TenantMembership(ControlPlaneBase):
    __tablename__ = "tenant_memberships"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenants.tenant_id"], name="fk_memberships_tenant"),
        ForeignKeyConstraint(["identity_id"], ["user_identities.identity_id"], name="fk_memberships_identity"),
        Index("ix_memberships_identity_status", "identity_id", "status"),
        UniqueConstraint("tenant_id", "identity_id", name="uq_tenant_membership_identity"),
    )

    membership_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    identity_id: Mapped[str] = mapped_column(String(36), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    joined_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow)


class TenantInvitation(ControlPlaneBase):
    __tablename__ = "tenant_invitations"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenants.tenant_id"], name="fk_invitations_tenant"),
        ForeignKeyConstraint(["accepted_identity_id"], ["user_identities.identity_id"], name="fk_invitations_identity"),
        Index("ix_invitations_email_status", "email_normalized", "status"),
    )

    invitation_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    email_normalized: Mapped[str] = mapped_column(String(254), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    invited_by: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime)
    accepted_identity_id: Mapped[str | None] = mapped_column(String(36))


class TenantDatabaseRegistry(ControlPlaneBase):
    __tablename__ = "tenant_database_registry"
    __table_args__ = (
        UniqueConstraint("connection_secret_ref", name="uq_tenant_database_secret_ref"),
    )

    tenant_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("tenants.tenant_id", ondelete="RESTRICT"), primary_key=True
    )
    database_name: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    database_username: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    connection_secret_ref: Mapped[str] = mapped_column(String(255), nullable=False)
    provisioning_status: Mapped[str] = mapped_column(String(20), nullable=False, default="provisioning")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow)
    provisioned_at: Mapped[datetime | None] = mapped_column(DateTime)


class ImportBatch(TenantDataBase):
    __tablename__ = "import_batches"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "import_type", "content_sha256",
            name="uq_import_batch_tenant_type_fingerprint",
        ),
        UniqueConstraint("tenant_id", "batch_id", name="uq_import_batch_tenant_batch"),
    )

    batch_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    import_type: Mapped[str] = mapped_column(String(32), nullable=False)
    source_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    row_counts: Mapped[dict[str, int]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow)
    created_by: Mapped[str] = mapped_column(String(128), nullable=False)


class SupplierRecord(TenantDataBase):
    __tablename__ = "suppliers"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "last_import_batch_id"],
            ["import_batches.tenant_id", "import_batches.batch_id"],
            name="fk_suppliers_last_import_batch",
        ),
    )

    tenant_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    supplier_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    supplier_name: Mapped[str] = mapped_column(String(255), nullable=False)
    country: Mapped[str | None] = mapped_column(String(128))
    state: Mapped[str | None] = mapped_column(String(128))
    district: Mapped[str | None] = mapped_column(String(128))
    city: Mapped[str | None] = mapped_column(String(128))
    latitude: Mapped[Decimal | None] = mapped_column(Numeric(10, 7))
    longitude: Mapped[Decimal | None] = mapped_column(Numeric(10, 7))
    last_import_batch_id: Mapped[str] = mapped_column(String(36), nullable=False)


class PurchaseOrderLine(TenantDataBase):
    __tablename__ = "purchase_orders"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "supplier_id"],
            ["suppliers.tenant_id", "suppliers.supplier_id"],
            name="fk_purchase_orders_supplier",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "last_import_batch_id"],
            ["import_batches.tenant_id", "import_batches.batch_id"],
            name="fk_purchase_orders_last_import_batch",
        ),
    )

    tenant_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    purchase_order_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    po_line_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    supplier_id: Mapped[str] = mapped_column(String(100), nullable=False)
    category: Mapped[str] = mapped_column(String(128), nullable=False)
    product: Mapped[str] = mapped_column(String(128), nullable=False)
    order_date: Mapped[date] = mapped_column(Date, nullable=False)
    promised_delivery_date: Mapped[date] = mapped_column(Date, nullable=False)
    quantity_ordered: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False)
    unit: Mapped[str] = mapped_column(String(32), nullable=False)
    last_import_batch_id: Mapped[str] = mapped_column(String(36), nullable=False)


class GoodsReceipt(TenantDataBase):
    __tablename__ = "goods_receipts"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "purchase_order_id", "po_line_id"],
            ["purchase_orders.tenant_id", "purchase_orders.purchase_order_id", "purchase_orders.po_line_id"],
            name="fk_goods_receipts_purchase_order_line",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "last_import_batch_id"],
            ["import_batches.tenant_id", "import_batches.batch_id"],
            name="fk_goods_receipts_last_import_batch",
        ),
    )

    tenant_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    receipt_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    purchase_order_id: Mapped[str] = mapped_column(String(100), nullable=False)
    po_line_id: Mapped[str] = mapped_column(String(100), nullable=False)
    receipt_date: Mapped[date] = mapped_column(Date, nullable=False)
    quantity_received: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    last_import_batch_id: Mapped[str] = mapped_column(String(36), nullable=False)


class QualityInspection(TenantDataBase):
    __tablename__ = "quality_inspections"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "receipt_id"],
            ["goods_receipts.tenant_id", "goods_receipts.receipt_id"],
            name="fk_quality_inspections_goods_receipt",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "last_import_batch_id"],
            ["import_batches.tenant_id", "import_batches.batch_id"],
            name="fk_quality_inspections_last_import_batch",
        ),
    )

    tenant_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    inspection_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    receipt_id: Mapped[str] = mapped_column(String(100), nullable=False)
    inspection_date: Mapped[date] = mapped_column(Date, nullable=False)
    quantity_inspected: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    quantity_accepted: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    quantity_rejected: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    grade: Mapped[str | None] = mapped_column(String(64))
    defect_notes: Mapped[str | None] = mapped_column(Text)
    last_import_batch_id: Mapped[str] = mapped_column(String(36), nullable=False)


class MarketPriceObservation(TenantDataBase):
    __tablename__ = "market_price_observations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "batch_id"],
            ["import_batches.tenant_id", "import_batches.batch_id"],
            name="fk_market_prices_import_batch",
        ),
        Index(
            "ix_market_prices_tenant_date_commodity",
            "tenant_id", "arrival_date", "commodity",
        ),
    )

    observation_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    batch_id: Mapped[str] = mapped_column(String(36), nullable=False)
    arrival_date: Mapped[date] = mapped_column(Date, nullable=False)
    state: Mapped[str] = mapped_column(String(128), nullable=False)
    district: Mapped[str] = mapped_column(String(128), nullable=False)
    market: Mapped[str] = mapped_column(String(128), nullable=False)
    commodity: Mapped[str] = mapped_column(String(128), nullable=False)
    variety: Mapped[str] = mapped_column(String(128), nullable=False)
    min_price: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    modal_price: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    max_price: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    price_unit: Mapped[str] = mapped_column(String(64), nullable=False)
    data_source: Mapped[str] = mapped_column(String(128), nullable=False)
    source_granularity: Mapped[str] = mapped_column(String(64), nullable=False)


class AuditEvent(TenantDataBase):
    __tablename__ = "audit_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "batch_id"],
            ["import_batches.tenant_id", "import_batches.batch_id"],
            name="fk_audit_events_import_batch",
        ),
        Index("ix_audit_events_tenant_created", "tenant_id", "created_at"),
    )

    event_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    batch_id: Mapped[str | None] = mapped_column(String(36))
    actor_id: Mapped[str] = mapped_column(String(128), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_key: Mapped[str] = mapped_column(String(255), nullable=False)
    event_data: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow)


class PersistenceError(RuntimeError):
    """Raised when Fresh Supply persistence is unavailable or misconfigured."""


def get_control_database_url(environ: Mapping[str, str] | None = None) -> str | None:
    """Read the control-plane URL, with a backwards-compatible legacy fallback."""
    values = environ if environ is not None else os.environ
    direct_url = (
        values.get("FRESH_SUPPLY_CONTROL_DATABASE_URL")
        or values.get("FRESH_SUPPLY_DATABASE_URL")
        or values.get("DATABASE_URL")
    )
    if direct_url:
        return direct_url

    host = values.get("DB_HOST")
    database = values.get("CONTROL_DB_NAME") or values.get("DB_NAME")
    username = values.get("CONTROL_DB_USER") or values.get("DB_USER")
    password = values.get("CONTROL_DB_PASSWORD") or values.get("DB_PASSWORD")
    if not all([host, database, username, password]):
        return None

    url = URL.create(
        "mysql+pymysql",
        username=username,
        password=password,
        host=host,
        port=int(values.get("DB_PORT", "3306")),
        database=database,
    )
    return url.render_as_string(hide_password=False)


def get_database_url(environ: Mapping[str, str] | None = None) -> str | None:
    """Backward-compatible alias for the control-plane database URL."""
    return get_control_database_url(environ)


def create_database_engine(
    database_url: str,
    *,
    connect_args: Mapping[str, Any] | None = None,
) -> Engine:
    """Create a pooled engine with stale-connection checks enabled.

    Pass verified PyMySQL TLS arguments when connecting to a hosted MySQL
    service. Local CI/Codespaces keeps the existing non-TLS default.
    """
    if not database_url:
        raise PersistenceError("A database URL is required.")
    return create_engine(
        database_url,
        connect_args=dict(connect_args or {}),
        pool_pre_ping=True,
        pool_recycle=1800,
        future=True,
    )


def check_database_connection(engine: Engine) -> None:
    with engine.connect() as connection:
        connection.exec_driver_sql("SELECT 1")


def _clean_value(value: Any) -> Any:
    if value is None or value is pd.NA:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(value, pd.Timestamp):
        return value.date()
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if hasattr(value, "item"):
        try:
            value = value.item()
        except (ValueError, TypeError):
            pass
    return value


def _decimal_value(value: Any) -> Decimal | None:
    cleaned = _clean_value(value)
    return None if cleaned is None else Decimal(str(cleaned))


def _canonical_value(value: Any) -> Any:
    cleaned = _clean_value(value)
    if cleaned is None:
        return None
    if isinstance(cleaned, (date, datetime)):
        return cleaned.isoformat()
    if isinstance(cleaned, Decimal):
        return str(cleaned)
    return cleaned


def _frame_fingerprint(frames: Mapping[str, pd.DataFrame]) -> str:
    canonical: dict[str, list[dict[str, Any]]] = {}
    for name in sorted(frames):
        frame = frames[name]
        rows = []
        for row in frame.to_dict(orient="records"):
            rows.append({str(key): _canonical_value(value) for key, value in row.items()})
        rows.sort(key=lambda item: json.dumps(item, sort_keys=True, default=str))
        canonical[name] = rows
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _create_batch(
    session: Session,
    *,
    tenant_id: str,
    import_type: str,
    source_filename: str,
    fingerprint: str,
    row_counts: dict[str, int],
    created_by: str,
) -> tuple[ImportBatch, bool]:
    existing = session.scalar(
        select(ImportBatch).where(
            ImportBatch.tenant_id == tenant_id,
            ImportBatch.import_type == import_type,
            ImportBatch.content_sha256 == fingerprint,
        )
    )
    if existing is not None:
        return existing, False

    batch = ImportBatch(
        batch_id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        import_type=import_type,
        source_filename=(source_filename or "uploaded-file")[:255],
        content_sha256=fingerprint,
        row_counts=row_counts,
        created_by=created_by[:128],
    )
    session.add(batch)
    session.flush()
    return batch, True


def _audit_import(
    session: Session,
    *,
    tenant_id: str,
    batch_id: str,
    created_by: str,
    import_type: str,
    row_counts: dict[str, int],
) -> None:
    session.add(
        AuditEvent(
            event_id=str(uuid.uuid4()),
            tenant_id=tenant_id,
            batch_id=batch_id,
            actor_id=created_by[:128],
            action="IMPORT_COMPLETED",
            entity_type=import_type,
            entity_key=batch_id,
            event_data={"row_counts": row_counts},
        )
    )


def save_procurement_import(
    engine: Engine,
    *,
    tenant_id: str,
    tables: Mapping[str, pd.DataFrame],
    source_filename: str = "procurement-upload",
    created_by: str = "codespaces-user",
) -> dict[str, Any]:
    """Persist validated supplier, PO, receipt and inspection data atomically.

    Existing records are updated by their tenant-scoped business keys. Repeating
    an identical import is idempotent and does not create another import batch.
    """
    if not tenant_id or len(tenant_id) > 64:
        raise PersistenceError("tenant_id must contain 1 to 64 characters.")

    validated = validate_procurement_tables(
        suppliers=tables["suppliers"],
        purchase_orders=tables["purchase_orders"],
        goods_receipts=tables["goods_receipts"],
        quality_inspections=tables["quality_inspections"],
    )
    counts = {name: int(len(frame)) for name, frame in validated.items()}
    fingerprint = _frame_fingerprint(validated)

    with Session(engine) as session:
        with session.begin():
            batch, created = _create_batch(
                session,
                tenant_id=tenant_id,
                import_type="procurement",
                source_filename=source_filename,
                fingerprint=fingerprint,
                row_counts=counts,
                created_by=created_by,
            )
            if not created:
                return {"batch_id": batch.batch_id, "created": False, "row_counts": batch.row_counts}

            for row in validated["suppliers"].to_dict(orient="records"):
                session.merge(
                    SupplierRecord(
                        tenant_id=tenant_id,
                        supplier_id=str(_clean_value(row["supplier_id"])),
                        supplier_name=str(_clean_value(row["supplier_name"])),
                        country=_clean_value(row.get("country")),
                        state=_clean_value(row.get("state")),
                        district=_clean_value(row.get("district")),
                        city=_clean_value(row.get("city")),
                        latitude=_decimal_value(row.get("latitude")),
                        longitude=_decimal_value(row.get("longitude")),
                        last_import_batch_id=batch.batch_id,
                    )
                )
            session.flush()

            for row in validated["purchase_orders"].to_dict(orient="records"):
                session.merge(
                    PurchaseOrderLine(
                        tenant_id=tenant_id,
                        purchase_order_id=str(_clean_value(row["purchase_order_id"])),
                        po_line_id=str(_clean_value(row["po_line_id"])),
                        supplier_id=str(_clean_value(row["supplier_id"])),
                        category=str(_clean_value(row["category"])),
                        product=str(_clean_value(row["product"])),
                        order_date=_clean_value(row["order_date"]),
                        promised_delivery_date=_clean_value(row["promised_delivery_date"]),
                        quantity_ordered=_decimal_value(row["quantity_ordered"]),
                        unit_price=_decimal_value(row["unit_price"]),
                        currency=str(_clean_value(row["currency"])),
                        unit=str(_clean_value(row["unit"])),
                        last_import_batch_id=batch.batch_id,
                    )
                )
            session.flush()

            for row in validated["goods_receipts"].to_dict(orient="records"):
                session.merge(
                    GoodsReceipt(
                        tenant_id=tenant_id,
                        receipt_id=str(_clean_value(row["receipt_id"])),
                        purchase_order_id=str(_clean_value(row["purchase_order_id"])),
                        po_line_id=str(_clean_value(row["po_line_id"])),
                        receipt_date=_clean_value(row["receipt_date"]),
                        quantity_received=_decimal_value(row["quantity_received"]),
                        last_import_batch_id=batch.batch_id,
                    )
                )
            session.flush()

            for row in validated["quality_inspections"].to_dict(orient="records"):
                session.merge(
                    QualityInspection(
                        tenant_id=tenant_id,
                        inspection_id=str(_clean_value(row["inspection_id"])),
                        receipt_id=str(_clean_value(row["receipt_id"])),
                        inspection_date=_clean_value(row["inspection_date"]),
                        quantity_inspected=_decimal_value(row["quantity_inspected"]),
                        quantity_accepted=_decimal_value(row["quantity_accepted"]),
                        quantity_rejected=_decimal_value(row["quantity_rejected"]),
                        grade=_clean_value(row.get("grade")),
                        defect_notes=_clean_value(row.get("defect_notes")),
                        last_import_batch_id=batch.batch_id,
                    )
                )

            _audit_import(
                session,
                tenant_id=tenant_id,
                batch_id=batch.batch_id,
                created_by=created_by,
                import_type="procurement",
                row_counts=counts,
            )

            result = {"batch_id": batch.batch_id, "created": True, "row_counts": counts}

    return result


def load_procurement_tables(engine: Engine, *, tenant_id: str) -> dict[str, pd.DataFrame]:
    """Load the current tenant-scoped procurement records as DataFrames."""
    with Session(engine) as session:
        suppliers = session.scalars(
            select(SupplierRecord).where(SupplierRecord.tenant_id == tenant_id)
            .order_by(SupplierRecord.supplier_id)
        ).all()
        purchase_orders = session.scalars(
            select(PurchaseOrderLine).where(PurchaseOrderLine.tenant_id == tenant_id)
            .order_by(PurchaseOrderLine.purchase_order_id, PurchaseOrderLine.po_line_id)
        ).all()
        receipts = session.scalars(
            select(GoodsReceipt).where(GoodsReceipt.tenant_id == tenant_id)
            .order_by(GoodsReceipt.receipt_date, GoodsReceipt.receipt_id)
        ).all()
        inspections = session.scalars(
            select(QualityInspection).where(QualityInspection.tenant_id == tenant_id)
            .order_by(QualityInspection.inspection_date, QualityInspection.inspection_id)
        ).all()

    def rows(items: list[Any], fields: list[str]) -> pd.DataFrame:
        return pd.DataFrame(
            [{field: getattr(item, field) for field in fields} for item in items],
            columns=fields,
        )

    return {
        "suppliers": rows(suppliers, [
            "supplier_id", "supplier_name", "country", "state", "district", "city", "latitude", "longitude",
        ]),
        "purchase_orders": rows(purchase_orders, [
            "purchase_order_id", "po_line_id", "supplier_id", "category", "product", "order_date",
            "promised_delivery_date", "quantity_ordered", "unit_price", "currency", "unit",
        ]),
        "goods_receipts": rows(receipts, [
            "receipt_id", "purchase_order_id", "po_line_id", "receipt_date", "quantity_received",
        ]),
        "quality_inspections": rows(inspections, [
            "inspection_id", "receipt_id", "inspection_date", "quantity_inspected",
            "quantity_accepted", "quantity_rejected", "grade", "defect_notes",
        ]),
    }


def save_market_price_import(
    engine: Engine,
    *,
    tenant_id: str,
    frame: pd.DataFrame,
    source_filename: str = "market-price-upload",
    created_by: str = "codespaces-user",
) -> dict[str, Any]:
    """Persist a validated daily market-price batch without overwriting history."""
    if not tenant_id or len(tenant_id) > 64:
        raise PersistenceError("tenant_id must contain 1 to 64 characters.")
    validated = prepare_market_price_data(frame)
    counts = {"market_price_observations": int(len(validated))}
    fingerprint = _frame_fingerprint({"market_prices": validated})

    with Session(engine) as session:
        with session.begin():
            batch, created = _create_batch(
                session,
                tenant_id=tenant_id,
                import_type="market_prices",
                source_filename=source_filename,
                fingerprint=fingerprint,
                row_counts=counts,
                created_by=created_by,
            )
            if not created:
                return {"batch_id": batch.batch_id, "created": False, "row_counts": batch.row_counts}

            for row in validated.to_dict(orient="records"):
                session.add(
                    MarketPriceObservation(
                        observation_id=str(uuid.uuid4()),
                        tenant_id=tenant_id,
                        batch_id=batch.batch_id,
                        arrival_date=_clean_value(row["arrival_date"]),
                        state=str(_clean_value(row["state"])),
                        district=str(_clean_value(row["district"])),
                        market=str(_clean_value(row["market"])),
                        commodity=str(_clean_value(row["commodity"])),
                        variety=str(_clean_value(row["variety"])),
                        min_price=_decimal_value(row["min_price"]),
                        modal_price=_decimal_value(row["modal_price"]),
                        max_price=_decimal_value(row["max_price"]),
                        price_unit=str(_clean_value(row["price_unit"])),
                        data_source=str(_clean_value(row.get("data_source", "AGMARKNET/eNAM user-supplied export"))),
                        source_granularity=str(_clean_value(row.get("source_granularity", "Daily mandi market benchmark"))),
                    )
                )
            _audit_import(
                session,
                tenant_id=tenant_id,
                batch_id=batch.batch_id,
                created_by=created_by,
                import_type="market_prices",
                row_counts=counts,
            )
            result = {"batch_id": batch.batch_id, "created": True, "row_counts": counts}

    return result


def load_market_price_observations(engine: Engine, *, tenant_id: str) -> pd.DataFrame:
    with Session(engine) as session:
        records = session.scalars(
            select(MarketPriceObservation)
            .where(MarketPriceObservation.tenant_id == tenant_id)
            .order_by(MarketPriceObservation.arrival_date, MarketPriceObservation.market)
        ).all()

    columns = [
        "arrival_date", "state", "district", "market", "commodity", "variety",
        "min_price", "modal_price", "max_price", "price_unit", "data_source", "source_granularity",
    ]
    return pd.DataFrame(
        [{column: getattr(record, column) for column in columns} for record in records],
        columns=columns,
    )


def list_import_batches(engine: Engine, *, tenant_id: str, limit: int = 20) -> pd.DataFrame:
    with Session(engine) as session:
        batches = session.scalars(
            select(ImportBatch)
            .where(ImportBatch.tenant_id == tenant_id)
            .order_by(ImportBatch.created_at.desc())
            .limit(max(1, min(limit, 100)))
        ).all()
    return pd.DataFrame(
        [
            {
                "batch_id": batch.batch_id,
                "import_type": batch.import_type,
                "source_filename": batch.source_filename,
                "row_counts": batch.row_counts,
                "created_at": batch.created_at,
                "created_by": batch.created_by,
            }
            for batch in batches
        ],
        columns=["batch_id", "import_type", "source_filename", "row_counts", "created_at", "created_by"],
    )
