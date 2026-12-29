from __future__ import annotations

import re
from typing import Iterable

import pandas as pd


TRANSACTION_COLUMNS = [
    "purchase_order_id",
    "supplier_id",
    "supplier_name",
    "category",
    "product",
    "po_date",
    "promised_delivery_date",
    "actual_delivery_date",
    "quantity_ordered",
    "quantity_received",
    "quantity_accepted",
    "unit_price",
    "currency",
    "unit",
]

MARKET_PRICE_COLUMNS = [
    "arrival_date",
    "state",
    "district",
    "market",
    "commodity",
    "variety",
    "min_price",
    "modal_price",
    "max_price",
    "price_unit",
]

# Common labels used by AGMARKNET / eNAM downloads and spreadsheet exports.
_COLUMN_ALIASES = {
    "arrivaldate": "arrival_date",
    "date": "arrival_date",
    "pricedate": "arrival_date",
    "state": "state",
    "statename": "state",
    "district": "district",
    "districtname": "district",
    "market": "market",
    "apmc": "market",
    "marketname": "market",
    "commodity": "commodity",
    "commodityname": "commodity",
    "variety": "variety",
    "grade": "grade",
    "minprice": "min_price",
    "minimumprice": "min_price",
    "modalprice": "modal_price",
    "maxprice": "max_price",
    "maximumprice": "max_price",
    "priceunit": "price_unit",
    "unit": "price_unit",
}


def _column_key(value: object) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value).strip().lower())


def _clean_text(series: pd.Series) -> pd.Series:
    return series.astype("string").str.strip().replace({"": pd.NA, "nan": pd.NA, "None": pd.NA})


def prepare_transaction_history(frame: pd.DataFrame) -> pd.DataFrame:
    """Validate and normalise buyer-provided purchase and receipt history.

    One row represents one supplier/product purchase-order line. Metrics are
    calculated only from supplied dates and quantities; missing evidence stays
    missing and is never filled with an assumed supplier score.
    """
    if frame is None or frame.empty:
        raise ValueError("The transaction file is empty.")

    result = frame.copy()
    result.columns = [str(column).strip().lower() for column in result.columns]
    missing = sorted(set(TRANSACTION_COLUMNS) - set(result.columns))
    if missing:
        raise ValueError("Missing required columns: " + ", ".join(missing))

    text_columns = [
        "purchase_order_id", "supplier_id", "supplier_name", "category",
        "product", "currency", "unit",
    ]
    for column in text_columns:
        result[column] = _clean_text(result[column])

    required_text = ["purchase_order_id", "supplier_id", "supplier_name", "category", "product", "currency", "unit"]
    blank_counts = {column: int(result[column].isna().sum()) for column in required_text}
    blank_counts = {column: count for column, count in blank_counts.items() if count}
    if blank_counts:
        raise ValueError(f"Blank values in required identifiers: {blank_counts}")

    for column in ["po_date", "promised_delivery_date", "actual_delivery_date"]:
        result[column] = pd.to_datetime(result[column], errors="coerce")
    invalid_dates = {
        column: int(result[column].isna().sum())
        for column in ["po_date", "promised_delivery_date"]
        if result[column].isna().any()
    }
    if invalid_dates:
        raise ValueError(f"Invalid or missing required dates: {invalid_dates}")

    for column in ["quantity_ordered", "quantity_received", "quantity_accepted", "unit_price"]:
        result[column] = pd.to_numeric(result[column], errors="coerce")
        if result[column].isna().any():
            raise ValueError(f"Column {column} contains blank or non-numeric values.")

    if (result["quantity_ordered"] <= 0).any():
        raise ValueError("quantity_ordered must be greater than zero.")
    if (result[["quantity_received", "quantity_accepted", "unit_price"]] < 0).any().any():
        raise ValueError("Received quantities, accepted quantities and unit prices cannot be negative.")
    if (result["quantity_accepted"] > result["quantity_received"]).any():
        raise ValueError("quantity_accepted cannot exceed quantity_received.")

    dated = result["actual_delivery_date"].notna()
    if (result.loc[dated, "actual_delivery_date"] < result.loc[dated, "po_date"]).any():
        raise ValueError("actual_delivery_date cannot be earlier than po_date.")
    if (result.loc[dated, "actual_delivery_date"] < result.loc[dated, "promised_delivery_date"] - pd.Timedelta(days=3650)).any():
        raise ValueError("Delivery dates contain an invalid date range.")

    result["is_delivered"] = result["actual_delivery_date"].notna() & result["quantity_received"].gt(0)
    result["is_on_time"] = (
        result["is_delivered"]
        & result["actual_delivery_date"].le(result["promised_delivery_date"])
    )
    result["delay_days"] = (
        result["actual_delivery_date"] - result["promised_delivery_date"]
    ).dt.total_seconds().div(86400).clip(lower=0)

    return result


def derive_supplier_performance(frame: pd.DataFrame) -> pd.DataFrame:
    """Build evidence-based supplier/product metrics from validated transactions."""
    transactions = prepare_transaction_history(frame)
    group_columns = [
        "supplier_id", "supplier_name", "category", "product", "currency", "unit",
    ]
    rows: list[dict] = []

    for keys, group in transactions.groupby(group_columns, dropna=False, sort=True):
        supplier_id, supplier_name, category, product, currency, unit = keys
        delivered = group[group["is_delivered"]]
        inspected = group[group["quantity_received"].gt(0)]
        total_ordered = float(group["quantity_ordered"].sum())
        total_received = float(group["quantity_received"].sum())
        total_accepted = float(group["quantity_accepted"].sum())
        dated_deliveries = delivered[delivered["actual_delivery_date"].notna()]
        on_time_count = int(dated_deliveries["is_on_time"].sum())
        received_weight = group["quantity_received"].clip(lower=0)
        weighted_price = (
            float((group["unit_price"] * received_weight).sum() / received_weight.sum())
            if received_weight.sum() > 0
            else float("nan")
        )

        quality_score = 100 * total_accepted / total_received if total_received > 0 else float("nan")
        on_time_pct = 100 * on_time_count / len(dated_deliveries) if len(dated_deliveries) else float("nan")
        rejection_pct = 100 * (total_received - total_accepted) / total_received if total_received > 0 else float("nan")
        fill_rate = 100 * total_received / total_ordered if total_ordered > 0 else float("nan")
        avg_delay = float(dated_deliveries["delay_days"].mean()) if len(dated_deliveries) else float("nan")
        avg_lead = (
            float((dated_deliveries["actual_delivery_date"] - dated_deliveries["po_date"]).dt.total_seconds().mean() / 86400)
            if len(dated_deliveries)
            else float("nan")
        )
        delivered_count = int(len(dated_deliveries))
        evidence_level = "Low" if delivered_count < 5 else ("Moderate" if delivered_count < 20 else "Higher")

        rows.append({
            "supplier_id": supplier_id,
            "supplier_name": supplier_name,
            "category": category,
            "product": product,
            "currency": currency,
            "unit": unit,
            "purchase_order_count": int(group["purchase_order_id"].nunique()),
            "delivered_order_count": delivered_count,
            "inspected_order_count": int(group.loc[group["quantity_received"].gt(0), "purchase_order_id"].nunique()),
            "on_time_delivery_pct": round(on_time_pct, 2) if pd.notna(on_time_pct) else pd.NA,
            "delivery_score": round(on_time_pct, 2) if pd.notna(on_time_pct) else pd.NA,
            "quality_score": round(quality_score, 2) if pd.notna(quality_score) else pd.NA,
            "rejection_rate_pct": round(rejection_pct, 2) if pd.notna(rejection_pct) else pd.NA,
            "order_fill_rate_pct": round(fill_rate, 2) if pd.notna(fill_rate) else pd.NA,
            "average_delay_days": round(avg_delay, 2) if pd.notna(avg_delay) else pd.NA,
            "average_lead_time_days": round(avg_lead, 2) if pd.notna(avg_lead) else pd.NA,
            "historical_weighted_unit_price": round(weighted_price, 4) if pd.notna(weighted_price) else pd.NA,
            "total_quantity_ordered": round(total_ordered, 4),
            "total_quantity_received": round(total_received, 4),
            "total_quantity_accepted": round(total_accepted, 4),
            "first_po_date": group["po_date"].min().date().isoformat(),
            "last_delivery_date": dated_deliveries["actual_delivery_date"].max().date().isoformat() if len(dated_deliveries) else pd.NA,
            "evidence_order_count": delivered_count,
            "evidence_level": evidence_level,
            "data_source": "Buyer-provided purchase and receipt history",
        })

    return pd.DataFrame(rows)


def prepare_market_price_data(frame: pd.DataFrame) -> pd.DataFrame:
    """Normalise AGMARKNET/eNAM-style daily mandi price exports.

    Market prices are benchmarks, not supplier quotations. The source unit is
    preserved because mandi datasets commonly publish prices per quintal.
    """
    if frame is None or frame.empty:
        raise ValueError("The market-price file is empty.")

    result = frame.copy()
    rename: dict[object, str] = {}
    for column in result.columns:
        key = _column_key(column)
        if key in _COLUMN_ALIASES:
            rename[column] = _COLUMN_ALIASES[key]
    result = result.rename(columns=rename)

    # A price-unit label is optional in the downloaded file; retain an explicit
    # source-unit default rather than silently converting values.
    if "price_unit" not in result.columns:
        result["price_unit"] = "INR/quintal (verify source export)"

    required = ["arrival_date", "state", "district", "market", "commodity", "variety", "min_price", "modal_price", "max_price"]
    missing = sorted(set(required) - set(result.columns))
    if missing:
        raise ValueError("Missing market-price fields: " + ", ".join(missing))

    result["arrival_date"] = pd.to_datetime(result["arrival_date"], errors="coerce")
    if result["arrival_date"].isna().any():
        raise ValueError("arrival_date contains invalid or blank dates.")
    for column in ["min_price", "modal_price", "max_price"]:
        result[column] = pd.to_numeric(result[column], errors="coerce")
        if result[column].isna().any() or (result[column] < 0).any():
            raise ValueError(f"{column} must contain non-negative numeric values.")
    invalid_range = (
        (result["min_price"] > result["modal_price"])
        | (result["modal_price"] > result["max_price"])
    )
    if invalid_range.any():
        raise ValueError("Prices must satisfy min_price <= modal_price <= max_price.")

    for column in ["state", "district", "market", "commodity", "variety", "price_unit"]:
        result[column] = _clean_text(result[column])
        if result[column].isna().any():
            raise ValueError(f"{column} contains blank values.")

    result["data_source"] = "AGMARKNET/eNAM user-supplied export"
    result["source_granularity"] = "Daily mandi market benchmark"
    return result.sort_values(["arrival_date", "state", "district", "market", "commodity"]).reset_index(drop=True)


def transaction_template() -> pd.DataFrame:
    """Return an empty import template with the supported transaction schema."""
    return pd.DataFrame(columns=TRANSACTION_COLUMNS)


def market_price_template() -> pd.DataFrame:
    """Return an empty import template for daily mandi market prices."""
    return pd.DataFrame(columns=MARKET_PRICE_COLUMNS)
