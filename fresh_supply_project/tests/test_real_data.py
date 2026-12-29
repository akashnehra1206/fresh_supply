import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd
import pytest

from src.real_data import (
    derive_supplier_performance,
    prepare_market_price_data,
    prepare_transaction_history,
    transaction_template,
    market_price_template,
)


def transaction_rows():
    return pd.DataFrame([
        {
            "purchase_order_id": "PO-1", "supplier_id": "S-1", "supplier_name": "Fresh Farms",
            "category": "Vegetables", "product": "Tomatoes", "po_date": "2026-01-01",
            "promised_delivery_date": "2026-01-03", "actual_delivery_date": "2026-01-03",
            "quantity_ordered": 100, "quantity_received": 100, "quantity_accepted": 95,
            "unit_price": 30, "currency": "INR", "unit": "kg",
        },
        {
            "purchase_order_id": "PO-2", "supplier_id": "S-1", "supplier_name": "Fresh Farms",
            "category": "Vegetables", "product": "Tomatoes", "po_date": "2026-01-05",
            "promised_delivery_date": "2026-01-07", "actual_delivery_date": "2026-01-09",
            "quantity_ordered": 100, "quantity_received": 90, "quantity_accepted": 81,
            "unit_price": 32, "currency": "INR", "unit": "kg",
        },
        {
            "purchase_order_id": "PO-3", "supplier_id": "S-2", "supplier_name": "Green Growers",
            "category": "Vegetables", "product": "Tomatoes", "po_date": "2026-01-08",
            "promised_delivery_date": "2026-01-10", "actual_delivery_date": None,
            "quantity_ordered": 50, "quantity_received": 0, "quantity_accepted": 0,
            "unit_price": 29, "currency": "INR", "unit": "kg",
        },
    ])


def test_transaction_history_derives_actual_quality_delivery_and_fill_metrics():
    result = derive_supplier_performance(transaction_rows())
    supplier = result[result["supplier_id"] == "S-1"].iloc[0]

    assert supplier["purchase_order_count"] == 2
    assert supplier["delivered_order_count"] == 2
    assert supplier["on_time_delivery_pct"] == 50
    assert supplier["delivery_score"] == 50
    assert supplier["quality_score"] == pytest.approx(round(176 / 190 * 100, 2))
    assert supplier["rejection_rate_pct"] == pytest.approx(round(14 / 190 * 100, 2))
    assert supplier["order_fill_rate_pct"] == 95
    assert supplier["average_delay_days"] == 1
    assert supplier["average_lead_time_days"] == 3
    assert supplier["historical_weighted_unit_price"] == pytest.approx(round((30 * 100 + 32 * 90) / 190, 4))
    assert supplier["evidence_level"] == "Low"
    assert supplier["data_source"] == "Buyer-provided purchase and receipt history"


def test_missing_delivery_history_stays_unrated_not_filled_with_scores():
    result = derive_supplier_performance(transaction_rows())
    supplier = result[result["supplier_id"] == "S-2"].iloc[0]

    assert pd.isna(supplier["delivery_score"])
    assert pd.isna(supplier["quality_score"])
    assert supplier["purchase_order_count"] == 1
    assert supplier["delivered_order_count"] == 0


def test_transaction_validation_rejects_accepted_quantity_above_received():
    data = transaction_rows()
    data.loc[0, "quantity_accepted"] = 101
    with pytest.raises(ValueError, match="cannot exceed"):
        prepare_transaction_history(data)


def test_transaction_template_contains_all_required_fields():
    assert list(transaction_template().columns) == [
        "purchase_order_id", "supplier_id", "supplier_name", "category", "product",
        "po_date", "promised_delivery_date", "actual_delivery_date",
        "quantity_ordered", "quantity_received", "quantity_accepted",
        "unit_price", "currency", "unit", "country", "state", "district", "city",
        "latitude", "longitude",
    ]


def test_market_price_import_normalises_agmarknet_style_headers_and_preserves_unit():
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
