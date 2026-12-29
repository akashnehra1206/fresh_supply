import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd
import pytest

from src.real_data import (
    build_real_supplier_scorecard, derive_supplier_performance_from_tables, goods_receipt_template,
    market_price_template, prepare_market_price_data,
    purchase_order_template, quality_inspection_template, supplier_template,
    validate_procurement_tables,
)


def sample_tables():
    suppliers = pd.DataFrame([
        {"supplier_id": "S-1", "supplier_name": "Fresh Farms", "country": "India",
         "state": "Uttar Pradesh", "district": "Agra", "city": "Agra",
         "latitude": 27.18, "longitude": 78.01},
        {"supplier_id": "S-2", "supplier_name": "Green Growers", "country": "India",
         "state": "Uttar Pradesh", "district": "Mathura", "city": "Mathura"},
    ])
    purchase_orders = pd.DataFrame([
        {"purchase_order_id": "PO-1", "po_line_id": "1", "supplier_id": "S-1",
         "category": "Vegetables", "product": "Tomatoes", "order_date": "2026-01-01",
         "promised_delivery_date": "2026-01-03", "quantity_ordered": 200,
         "unit_price": 30, "currency": "INR", "unit": "kg"},
        {"purchase_order_id": "PO-2", "po_line_id": "1", "supplier_id": "S-1",
         "category": "Vegetables", "product": "Tomatoes", "order_date": "2026-01-05",
         "promised_delivery_date": "2026-01-07", "quantity_ordered": 100,
         "unit_price": 32, "currency": "INR", "unit": "kg"},
        {"purchase_order_id": "PO-3", "po_line_id": "1", "supplier_id": "S-2",
         "category": "Vegetables", "product": "Tomatoes", "order_date": "2026-01-08",
         "promised_delivery_date": "2026-01-10", "quantity_ordered": 50,
         "unit_price": 29, "currency": "INR", "unit": "kg"},
    ])
    receipts = pd.DataFrame([
        {"receipt_id": "GR-1", "purchase_order_id": "PO-1", "po_line_id": "1",
         "receipt_date": "2026-01-03", "quantity_received": 100},
        {"receipt_id": "GR-2", "purchase_order_id": "PO-1", "po_line_id": "1",
         "receipt_date": "2026-01-04", "quantity_received": 90},
        {"receipt_id": "GR-3", "purchase_order_id": "PO-2", "po_line_id": "1",
         "receipt_date": "2026-01-09", "quantity_received": 90},
        {"receipt_id": "GR-4", "purchase_order_id": "PO-3", "po_line_id": "1",
         "receipt_date": "2026-01-10", "quantity_received": 50},
    ])
    inspections = pd.DataFrame([
        {"inspection_id": "QI-1", "receipt_id": "GR-1", "inspection_date": "2026-01-03",
         "quantity_inspected": 100, "quantity_accepted": 95, "quantity_rejected": 5,
         "grade": "A", "defect_notes": ""},
        {"inspection_id": "QI-2", "receipt_id": "GR-2", "inspection_date": "2026-01-04",
         "quantity_inspected": 90, "quantity_accepted": 81, "quantity_rejected": 9,
         "grade": "B", "defect_notes": "Soft fruit"},
        {"inspection_id": "QI-3", "receipt_id": "GR-3", "inspection_date": "2026-01-09",
         "quantity_inspected": 90, "quantity_accepted": 81, "quantity_rejected": 9,
         "grade": "B", "defect_notes": ""},
    ])
    return {"suppliers": suppliers, "purchase_orders": purchase_orders,
            "goods_receipts": receipts, "quality_inspections": inspections}


def test_normalised_templates_expose_separate_record_types():
    assert "supplier_id" in supplier_template().columns
    assert "purchase_order_id" in purchase_order_template().columns
    assert "receipt_id" in goods_receipt_template().columns
    assert "inspection_id" in quality_inspection_template().columns
    assert "receipt_id" not in purchase_order_template().columns


def test_linked_tables_derive_partial_delivery_and_quality_metrics():
    tables = validate_procurement_tables(**sample_tables())
    result = derive_supplier_performance_from_tables(tables)
    supplier = result[result["supplier_id"] == "S-1"].iloc[0]

    assert supplier["purchase_order_count"] == 2
    assert supplier["purchase_order_line_count"] == 2
    assert supplier["receipt_count"] == 3
    assert supplier["delivered_po_line_count"] == 2
    assert supplier["quality_inspection_count"] == 3
    assert supplier["order_fill_rate_pct"] == pytest.approx(93.33)
    assert supplier["on_time_delivery_pct"] == pytest.approx(35.71)
    assert supplier["average_delay_days"] == pytest.approx(0.96)
    assert supplier["quality_score"] == pytest.approx(91.79)
    assert supplier["rejection_rate_pct"] == pytest.approx(8.21)
    assert supplier["historical_weighted_po_unit_price"] == pytest.approx(30.6429)
    assert supplier["evidence_level"] == "Low"
    assert supplier["data_source"].startswith("Buyer-provided")



def test_pending_purchase_orders_can_exist_without_receipts_or_inspections():
    tables = sample_tables()
    tables["goods_receipts"] = pd.DataFrame(columns=[
        "receipt_id", "purchase_order_id", "po_line_id", "receipt_date", "quantity_received",
    ])
    tables["quality_inspections"] = pd.DataFrame(columns=[
        "inspection_id", "receipt_id", "inspection_date", "quantity_inspected",
        "quantity_accepted", "quantity_rejected", "grade", "defect_notes",
    ])
    result = derive_supplier_performance_from_tables(validate_procurement_tables(**tables))
    supplier = result[result["supplier_id"] == "S-1"].iloc[0]
    assert supplier["purchase_order_count"] == 2
    assert supplier["receipt_count"] == 0
    assert pd.isna(supplier["delivery_score"])
    assert pd.isna(supplier["quality_score"])
    assert pd.isna(supplier["historical_weighted_po_unit_price"])

def test_supplier_without_quality_inspections_is_not_given_a_synthetic_quality_score():
    tables = sample_tables()
    tables["quality_inspections"] = tables["quality_inspections"][
        tables["quality_inspections"]["receipt_id"] != "GR-4"
    ]
    result = derive_supplier_performance_from_tables(validate_procurement_tables(**tables))
    supplier = result[result["supplier_id"] == "S-2"].iloc[0]
    assert pd.isna(supplier["quality_score"])
    assert pd.isna(supplier["rejection_rate_pct"])


def test_validation_rejects_purchase_order_for_unknown_supplier():
    tables = sample_tables()
    tables["purchase_orders"].loc[0, "supplier_id"] = "UNKNOWN"
    with pytest.raises(ValueError, match="unknown supplier"):
        validate_procurement_tables(**tables)


def test_validation_rejects_receipt_for_unknown_purchase_order_line():
    tables = sample_tables()
    tables["goods_receipts"].loc[0, "po_line_id"] = "UNKNOWN"
    with pytest.raises(ValueError, match="unknown purchase-order line"):
        validate_procurement_tables(**tables)


def test_validation_rejects_inspection_quantity_above_receipt_quantity():
    tables = sample_tables()
    tables["quality_inspections"].loc[0, "quantity_inspected"] = 110
    tables["quality_inspections"].loc[0, "quantity_accepted"] = 105
    tables["quality_inspections"].loc[0, "quantity_rejected"] = 5
    with pytest.raises(ValueError, match="exceed the quantity received"):
        validate_procurement_tables(**tables)


def test_validation_rejects_accepted_and_rejected_quantity_that_do_not_reconcile():
    tables = sample_tables()
    tables["quality_inspections"].loc[0, "quantity_accepted"] = 96
    with pytest.raises(ValueError, match="must equal"):
        validate_procurement_tables(**tables)


def test_market_price_import_normalises_agmarknet_headers_and_preserves_unit():
    source = pd.DataFrame([{
        "Arrival Date": "2026-12-28", "State": "Uttar Pradesh", "District": "Agra",
        "Market": "Agra", "Commodity": "Tomato", "Variety": "Local",
        "Min Price": 1800, "Modal Price": 2200, "Max Price": 2500,
    }])
    result = prepare_market_price_data(source)
    assert result.iloc[0]["commodity"] == "Tomato"
    assert result.iloc[0]["modal_price"] == 2200
    assert result.iloc[0]["price_unit"].startswith("INR/quintal")
    assert result.iloc[0]["source_granularity"] == "Daily mandi market benchmark"


def test_market_price_import_rejects_inconsistent_price_range():
    source = pd.DataFrame([{
        "arrival_date": "2026-12-28", "state": "UP", "district": "Agra",
        "market": "Agra", "commodity": "Tomato", "variety": "Local",
        "min_price": 2500, "modal_price": 2200, "max_price": 2700,
    }])
    with pytest.raises(ValueError, match="min_price"):
        prepare_market_price_data(source)


def test_market_price_template_has_expected_schema():
    assert list(market_price_template().columns) == [
        "arrival_date", "state", "district", "market", "commodity",
        "variety", "min_price", "modal_price", "max_price", "price_unit",
    ]



def test_real_supplier_scorecard_keeps_unverified_dimensions_missing_and_builds_peer_price():
    tables = sample_tables()
    # Add a second supplier with an observed tomato PO price so the relative
    # price indicator can be calculated for a like-for-like comparison.
    tables["purchase_orders"].loc[
        tables["purchase_orders"]["supplier_id"].eq("S-2"), "unit_price"
    ] = 28
    tables["purchase_orders"].loc[
        tables["purchase_orders"]["supplier_id"].eq("S-2"), "quantity_ordered"
    ] = 50

    scorecard = build_real_supplier_scorecard(tables)
    supplier_a = scorecard[scorecard["supplier_id"].eq("S-1")].iloc[0]
    supplier_b = scorecard[scorecard["supplier_id"].eq("S-2")].iloc[0]

    assert supplier_a["supplier_product_key"] != supplier_b["supplier_product_key"]
    assert supplier_a["delivery_score"] == pytest.approx(35.71)
    assert supplier_a["quality_score"] == pytest.approx(91.79)
    assert supplier_a["financial_stability"] is pd.NA or pd.isna(supplier_a["financial_stability"])
    assert pd.isna(supplier_a["sustainability_score"])
    assert pd.isna(supplier_a["certification_score"])
    assert pd.isna(supplier_a["risk_score"])
    assert supplier_a["risk_level"] == "Not assessed"
    assert supplier_a["data_mode"] == "workspace"
    assert supplier_a["price_comparison_group_count"] == 2
    assert supplier_b["price_competitiveness"] > supplier_a["price_competitiveness"]
    assert supplier_a["price_comparison_status"] == "Relative historical PO price"


def test_real_supplier_scorecard_does_not_create_price_score_without_peer():
    tables = sample_tables()
    tables["purchase_orders"] = tables["purchase_orders"][
        tables["purchase_orders"]["supplier_id"].eq("S-1")
    ].copy()
    supplier_ids = set(tables["purchase_orders"]["supplier_id"])
    tables["suppliers"] = tables["suppliers"][
        tables["suppliers"]["supplier_id"].isin(supplier_ids)
    ].copy()
    valid_lines = set(zip(
        tables["purchase_orders"]["purchase_order_id"],
        tables["purchase_orders"]["po_line_id"],
    ))
    tables["goods_receipts"] = tables["goods_receipts"].loc[
        tables["goods_receipts"].apply(
            lambda row: (row["purchase_order_id"], row["po_line_id"]) in valid_lines, axis=1
        )
    ].copy()
    receipt_ids = set(tables["goods_receipts"]["receipt_id"])
    tables["quality_inspections"] = tables["quality_inspections"][
        tables["quality_inspections"]["receipt_id"].isin(receipt_ids)
    ].copy()

    scorecard = build_real_supplier_scorecard(tables)
    assert scorecard["price_competitiveness"].isna().all()
    assert scorecard["price_comparison_status"].eq("Not enough comparable suppliers").all()
