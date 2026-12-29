from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import delete
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.identity import provision_tenant
from src.persistence import (
    AuditEvent,
    Tenant,
    GoodsReceipt,
    ImportBatch,
    MarketPriceObservation,
    PurchaseOrderLine,
    QualityInspection,
    SupplierRecord,
    create_database_engine,
    list_import_batches,
    load_market_price_observations,
    load_procurement_tables,
    save_market_price_import,
    save_procurement_import,
)
from src.real_data import derive_supplier_performance_from_tables


def procurement_tables():
    return {
        "suppliers": pd.DataFrame([
            {
                "supplier_id": "SUP-1",
                "supplier_name": "Fresh Farms",
                "country": "India",
                "state": "Uttar Pradesh",
                "district": "Agra",
                "city": "Agra",
                "latitude": 27.18,
                "longitude": 78.01,
            },
        ]),
        "purchase_orders": pd.DataFrame([
            {
                "purchase_order_id": "PO-1",
                "po_line_id": "1",
                "supplier_id": "SUP-1",
                "category": "Vegetables",
                "product": "Tomatoes",
                "order_date": "2026-12-01",
                "promised_delivery_date": "2026-12-04",
                "quantity_ordered": 100,
                "unit_price": 30,
                "currency": "INR",
                "unit": "kg",
            },
        ]),
        "goods_receipts": pd.DataFrame([
            {
                "receipt_id": "GR-1",
                "purchase_order_id": "PO-1",
                "po_line_id": "1",
                "receipt_date": "2026-12-04",
                "quantity_received": 60,
            },
            {
                "receipt_id": "GR-2",
                "purchase_order_id": "PO-1",
                "po_line_id": "1",
                "receipt_date": "2026-12-05",
                "quantity_received": 30,
            },
        ]),
        "quality_inspections": pd.DataFrame([
            {
                "inspection_id": "QI-1",
                "receipt_id": "GR-1",
                "inspection_date": "2026-12-04",
                "quantity_inspected": 60,
                "quantity_accepted": 57,
                "quantity_rejected": 3,
                "grade": "A",
                "defect_notes": "",
            },
            {
                "inspection_id": "QI-2",
                "receipt_id": "GR-2",
                "inspection_date": "2026-12-05",
                "quantity_inspected": 30,
                "quantity_accepted": 27,
                "quantity_rejected": 3,
                "grade": "B",
                "defect_notes": "Soft fruit",
            },
        ]),
    }


@pytest.fixture
def mysql_context():
    control_url = os.getenv("FRESH_SUPPLY_CONTROL_DATABASE_URL") or os.getenv("FRESH_SUPPLY_DATABASE_URL")
    tenant_url = os.getenv("FRESH_SUPPLY_TEST_DATABASE_URL") or os.getenv("FRESH_SUPPLY_TENANT_MIGRATION_DATABASE_URL")
    if not control_url or not tenant_url:
        pytest.skip(
            "Set FRESH_SUPPLY_CONTROL_DATABASE_URL and FRESH_SUPPLY_TEST_DATABASE_URL "
            "to run MySQL persistence integration tests."
        )

    control_engine = create_database_engine(control_url)
    engine = create_database_engine(tenant_url)
    tenant_id = f"test-{uuid.uuid4().hex}"
    provision_tenant(control_engine, tenant_id=tenant_id, tenant_name="Persistence integration test")
    yield engine, tenant_id, control_engine

    with Session(engine) as session:
        with session.begin():
            session.execute(delete(AuditEvent).where(AuditEvent.tenant_id == tenant_id))
            session.execute(delete(MarketPriceObservation).where(MarketPriceObservation.tenant_id == tenant_id))
            session.execute(delete(QualityInspection).where(QualityInspection.tenant_id == tenant_id))
            session.execute(delete(GoodsReceipt).where(GoodsReceipt.tenant_id == tenant_id))
            session.execute(delete(PurchaseOrderLine).where(PurchaseOrderLine.tenant_id == tenant_id))
            session.execute(delete(SupplierRecord).where(SupplierRecord.tenant_id == tenant_id))
            session.execute(delete(ImportBatch).where(ImportBatch.tenant_id == tenant_id))
    with Session(control_engine) as session:
        with session.begin():
            session.execute(delete(Tenant).where(Tenant.tenant_id == tenant_id))
    engine.dispose()
    control_engine.dispose()


def test_procurement_import_persists_linked_records_and_derives_metrics(mysql_context):
    engine, tenant_id, control_engine = mysql_context
    tables = procurement_tables()

    saved = save_procurement_import(
        engine,
        tenant_id=tenant_id,
        tables=tables,
        source_filename="supplier-po-receipts.xlsx",
        created_by="test-suite",
    )

    assert saved["created"] is True
    assert saved["row_counts"] == {
        "suppliers": 1,
        "purchase_orders": 1,
        "goods_receipts": 2,
        "quality_inspections": 2,
    }

    loaded = load_procurement_tables(engine, tenant_id=tenant_id)
    assert len(loaded["suppliers"]) == 1
    assert len(loaded["purchase_orders"]) == 1
    assert len(loaded["goods_receipts"]) == 2
    assert len(loaded["quality_inspections"]) == 2

    metrics = derive_supplier_performance_from_tables(loaded)
    supplier = metrics.iloc[0]
    assert supplier["supplier_id"] == "SUP-1"
    assert supplier["order_fill_rate_pct"] == pytest.approx(90.0)
    assert supplier["on_time_delivery_pct"] == pytest.approx(66.67)
    assert supplier["quality_score"] == pytest.approx(93.33)


def test_reimporting_identical_procurement_file_is_idempotent(mysql_context):
    engine, tenant_id, control_engine = mysql_context
    tables = procurement_tables()

    first = save_procurement_import(
        engine, tenant_id=tenant_id, tables=tables, source_filename="same.csv"
    )
    second = save_procurement_import(
        engine, tenant_id=tenant_id, tables=tables, source_filename="same.csv"
    )

    assert first["created"] is True
    assert second["created"] is False
    assert second["batch_id"] == first["batch_id"]
    assert len(list_import_batches(engine, tenant_id=tenant_id)) == 1


def test_same_business_keys_are_isolated_by_tenant(mysql_context):
    engine, tenant_a, control_engine = mysql_context
    tenant_b = f"{tenant_a}-other"
    provision_tenant(control_engine, tenant_id=tenant_b, tenant_name="Second test tenant")
    tables_a = procurement_tables()
    tables_b = procurement_tables()
    tables_b["suppliers"].loc[0, "supplier_name"] = "Different Tenant Farms"

    save_procurement_import(engine, tenant_id=tenant_a, tables=tables_a)
    save_procurement_import(engine, tenant_id=tenant_b, tables=tables_b)

    loaded_a = load_procurement_tables(engine, tenant_id=tenant_a)
    loaded_b = load_procurement_tables(engine, tenant_id=tenant_b)

    assert loaded_a["suppliers"].iloc[0]["supplier_name"] == "Fresh Farms"
    assert loaded_b["suppliers"].iloc[0]["supplier_name"] == "Different Tenant Farms"

    with Session(engine) as session:
        with session.begin():
            for model in [
                AuditEvent, QualityInspection, GoodsReceipt, PurchaseOrderLine,
                SupplierRecord, ImportBatch,
            ]:
                session.execute(delete(model).where(model.tenant_id == tenant_b))
    with Session(control_engine) as session:
        with session.begin():
            session.execute(delete(Tenant).where(Tenant.tenant_id == tenant_b))


def test_market_price_import_is_persisted_and_idempotent(mysql_context):
    engine, tenant_id, control_engine = mysql_context
    market_prices = pd.DataFrame([{
        "arrival_date": "2026-12-28",
        "state": "Uttar Pradesh",
        "district": "Agra",
        "market": "Agra",
        "commodity": "Tomato",
        "variety": "Local",
        "min_price": 1800,
        "modal_price": 2200,
        "max_price": 2500,
        "price_unit": "INR/quintal",
    }])

    first = save_market_price_import(
        engine, tenant_id=tenant_id, frame=market_prices, source_filename="mandi.csv"
    )
    second = save_market_price_import(
        engine, tenant_id=tenant_id, frame=market_prices, source_filename="mandi.csv"
    )
    loaded = load_market_price_observations(engine, tenant_id=tenant_id)

    assert first["created"] is True
    assert second["created"] is False
    assert len(loaded) == 1
    assert loaded.iloc[0]["modal_price"] == pytest.approx(2200)
    assert loaded.iloc[0]["price_unit"] == "INR/quintal"
