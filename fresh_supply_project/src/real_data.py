from __future__ import annotations

import re
from typing import Any

import pandas as pd


SUPPLIER_COLUMNS = [
    "supplier_id", "supplier_name", "country", "state", "district", "city",
    "latitude", "longitude",
]
PURCHASE_ORDER_COLUMNS = [
    "purchase_order_id", "po_line_id", "supplier_id", "category", "product",
    "order_date", "promised_delivery_date", "quantity_ordered",
    "unit_price", "currency", "unit",
]
GOODS_RECEIPT_COLUMNS = [
    "receipt_id", "purchase_order_id", "po_line_id", "receipt_date", "quantity_received",
]
QUALITY_INSPECTION_COLUMNS = [
    "inspection_id", "receipt_id", "inspection_date", "quantity_inspected",
    "quantity_accepted", "quantity_rejected", "grade", "defect_notes",
]
MARKET_PRICE_COLUMNS = [
    "arrival_date", "state", "district", "market", "commodity", "variety",
    "min_price", "modal_price", "max_price", "price_unit",
]

_COLUMN_ALIASES = {
    "arrivaldate": "arrival_date", "date": "arrival_date", "pricedate": "arrival_date",
    "state": "state", "statename": "state", "district": "district",
    "districtname": "district", "market": "market", "apmc": "market",
    "marketname": "market", "commodity": "commodity",
    "commodityname": "commodity", "variety": "variety", "grade": "grade",
    "minprice": "min_price", "minimumprice": "min_price",
    "modalprice": "modal_price", "maxprice": "max_price",
    "maximumprice": "max_price", "priceunit": "price_unit", "unit": "price_unit",
}


def _column_key(value: object) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value).strip().lower())


def _clean_text(series: pd.Series) -> pd.Series:
    return series.astype("string").str.strip().replace({"": pd.NA, "nan": pd.NA, "None": pd.NA})


def _require_columns(
    frame: pd.DataFrame,
    required: list[str],
    label: str,
    allow_empty: bool = False,
) -> pd.DataFrame:
    if frame is None or (frame.empty and not allow_empty):
        raise ValueError(f"{label} file is empty.")
    result = frame.copy()
    result.columns = [str(column).strip().lower() for column in result.columns]
    missing = sorted(set(required) - set(result.columns))
    if missing:
        raise ValueError(f"{label} is missing required columns: " + ", ".join(missing))
    return result


def _require_unique(frame: pd.DataFrame, columns: list[str], label: str) -> None:
    duplicate = frame.duplicated(columns, keep=False)
    if duplicate.any():
        examples = frame.loc[duplicate, columns].head(5).to_dict("records")
        raise ValueError(f"{label} contains duplicate key(s) {columns}: {examples}")


def _parse_dates(frame: pd.DataFrame, columns: list[str], label: str) -> pd.DataFrame:
    result = frame.copy()
    for column in columns:
        result[column] = pd.to_datetime(result[column], errors="coerce")
        if result[column].isna().any():
            raise ValueError(f"{label}.{column} contains missing or invalid dates.")
    return result


def _parse_numeric(frame: pd.DataFrame, columns: list[str], label: str) -> pd.DataFrame:
    result = frame.copy()
    for column in columns:
        result[column] = pd.to_numeric(result[column], errors="coerce")
        if result[column].isna().any():
            raise ValueError(f"{label}.{column} contains blank or non-numeric values.")
        if (result[column] < 0).any():
            raise ValueError(f"{label}.{column} cannot contain negative values.")
    return result


def prepare_supplier_master(frame: pd.DataFrame) -> pd.DataFrame:
    result = _require_columns(frame, ["supplier_id", "supplier_name"], "Supplier master")
    for column in ["country", "state", "district", "city"]:
        if column not in result:
            result[column] = pd.NA
        result[column] = _clean_text(result[column])
    for column in ["latitude", "longitude"]:
        if column not in result:
            result[column] = pd.NA
        result[column] = pd.to_numeric(result[column], errors="coerce")
    for column in ["supplier_id", "supplier_name"]:
        result[column] = _clean_text(result[column])
        if result[column].isna().any():
            raise ValueError(f"Supplier master.{column} cannot be blank.")
    _require_unique(result, ["supplier_id"], "Supplier master")
    if result["latitude"].notna().any() and not result.loc[result["latitude"].notna(), "latitude"].between(-90, 90).all():
        raise ValueError("Supplier master.latitude must be between -90 and 90.")
    if result["longitude"].notna().any() and not result.loc[result["longitude"].notna(), "longitude"].between(-180, 180).all():
        raise ValueError("Supplier master.longitude must be between -180 and 180.")
    return result


def prepare_purchase_orders(frame: pd.DataFrame) -> pd.DataFrame:
    required = PURCHASE_ORDER_COLUMNS
    result = _require_columns(frame, required, "Purchase orders")
    for column in ["purchase_order_id", "po_line_id", "supplier_id", "category", "product", "currency", "unit"]:
        result[column] = _clean_text(result[column])
        if result[column].isna().any():
            raise ValueError(f"Purchase orders.{column} cannot be blank.")
    _require_unique(result, ["purchase_order_id", "po_line_id"], "Purchase orders")
    result = _parse_dates(result, ["order_date", "promised_delivery_date"], "Purchase orders")
    result = _parse_numeric(result, ["quantity_ordered", "unit_price"], "Purchase orders")
    if (result["quantity_ordered"] <= 0).any():
        raise ValueError("Purchase orders.quantity_ordered must be greater than zero.")
    if (result["unit_price"] <= 0).any():
        raise ValueError("Purchase orders.unit_price must be greater than zero.")
    if (result["promised_delivery_date"] < result["order_date"]).any():
        raise ValueError("Purchase orders.promised_delivery_date cannot precede order_date.")
    return result


def prepare_goods_receipts(frame: pd.DataFrame, purchase_orders: pd.DataFrame | None = None) -> pd.DataFrame:
    result = _require_columns(frame, GOODS_RECEIPT_COLUMNS, "Goods receipts", allow_empty=True)
    for column in ["receipt_id", "purchase_order_id", "po_line_id"]:
        result[column] = _clean_text(result[column])
        if result[column].isna().any():
            raise ValueError(f"Goods receipts.{column} cannot be blank.")
    _require_unique(result, ["receipt_id"], "Goods receipts")
    result = _parse_dates(result, ["receipt_date"], "Goods receipts")
    result = _parse_numeric(result, ["quantity_received"], "Goods receipts")
    if (result["quantity_received"] <= 0).any():
        raise ValueError("Goods receipts.quantity_received must be greater than zero.")
    if purchase_orders is not None:
        po_keys = set(zip(purchase_orders["purchase_order_id"], purchase_orders["po_line_id"]))
        receipt_keys = list(zip(result["purchase_order_id"], result["po_line_id"]))
        unknown = sorted(set(key for key in receipt_keys if key not in po_keys))
        if unknown:
            raise ValueError(f"Goods receipts reference unknown purchase-order line(s): {unknown[:5]}")
        po_dates = purchase_orders[["purchase_order_id", "po_line_id", "order_date"]]
        joined = result.merge(po_dates, on=["purchase_order_id", "po_line_id"], how="left", validate="many_to_one")
        if (joined["receipt_date"] < joined["order_date"]).any():
            raise ValueError("Goods receipts.receipt_date cannot precede order_date.")
    return result


def prepare_quality_inspections(
    frame: pd.DataFrame,
    goods_receipts: pd.DataFrame | None = None,
) -> pd.DataFrame:
    result = _require_columns(frame, QUALITY_INSPECTION_COLUMNS, "Quality inspections", allow_empty=True)
    for column in ["inspection_id", "receipt_id"]:
        result[column] = _clean_text(result[column])
        if result[column].isna().any():
            raise ValueError(f"Quality inspections.{column} cannot be blank.")
    _require_unique(result, ["inspection_id"], "Quality inspections")
    for column in ["grade", "defect_notes"]:
        if column not in result:
            result[column] = pd.NA
        result[column] = _clean_text(result[column])
    result = _parse_dates(result, ["inspection_date"], "Quality inspections")
    result = _parse_numeric(
        result,
        ["quantity_inspected", "quantity_accepted", "quantity_rejected"],
        "Quality inspections",
    )
    if (result["quantity_inspected"] <= 0).any():
        raise ValueError("Quality inspections.quantity_inspected must be greater than zero.")
    difference = (
        result["quantity_accepted"] + result["quantity_rejected"] - result["quantity_inspected"]
    ).abs()
    if (difference > 1e-6).any():
        raise ValueError("For each inspection, quantity_accepted + quantity_rejected must equal quantity_inspected.")
    if goods_receipts is not None:
        receipt_keys = set(goods_receipts["receipt_id"])
        unknown = sorted(set(result["receipt_id"]) - receipt_keys)
        if unknown:
            raise ValueError(f"Quality inspections reference unknown receipt_id(s): {unknown[:5]}")
        receipt_dates = goods_receipts[["receipt_id", "receipt_date", "quantity_received"]]
        joined = result.merge(receipt_dates, on="receipt_id", how="left", validate="many_to_one")
        if (joined["inspection_date"] < joined["receipt_date"]).any():
            raise ValueError("Quality inspections.inspection_date cannot precede receipt_date.")
        inspected = joined.groupby("receipt_id", as_index=False)["quantity_inspected"].sum()
        inspected = inspected.merge(receipt_dates, on="receipt_id", how="left", validate="one_to_one")
        if (inspected["quantity_inspected"] - inspected["quantity_received"] > 1e-6).any():
            raise ValueError("Total inspected quantity cannot exceed the quantity received for a receipt.")
    return result


def validate_procurement_tables(
    suppliers: pd.DataFrame,
    purchase_orders: pd.DataFrame,
    goods_receipts: pd.DataFrame,
    quality_inspections: pd.DataFrame,
) -> dict[str, pd.DataFrame]:
    """Validate the four linked tables and return normalised copies."""
    supplier_data = prepare_supplier_master(suppliers)
    po_data = prepare_purchase_orders(purchase_orders)
    if not set(po_data["supplier_id"]).issubset(set(supplier_data["supplier_id"])):
        unknown = sorted(set(po_data["supplier_id"]) - set(supplier_data["supplier_id"]))
        raise ValueError(f"Purchase orders reference unknown supplier_id(s): {unknown[:5]}")
    receipt_data = prepare_goods_receipts(goods_receipts, po_data)
    inspection_data = prepare_quality_inspections(quality_inspections, receipt_data)
    return {
        "suppliers": supplier_data,
        "purchase_orders": po_data,
        "goods_receipts": receipt_data,
        "quality_inspections": inspection_data,
    }


def derive_supplier_performance_from_tables(tables: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Calculate supplier/product metrics from linked PO, receipt and inspection records.

    Delivery metrics are receipt-event and received-quantity weighted. Quality
    metrics are accepted quantity divided by inspected quantity. Price uses
    the PO unit price weighted by received quantity; invoice price is not
    available unless separately imported.
    """
    suppliers = prepare_supplier_master(tables["suppliers"])
    pos = prepare_purchase_orders(tables["purchase_orders"])
    receipts = prepare_goods_receipts(tables["goods_receipts"], pos)
    inspections = prepare_quality_inspections(tables["quality_inspections"], receipts)

    po = pos.merge(
        suppliers[["supplier_id", "supplier_name", "country", "state", "district", "city", "latitude", "longitude"]],
        on="supplier_id", how="left", validate="many_to_one",
        suffixes=("", "_master"),
    )
    receipt_detail = receipts.merge(
        po[["purchase_order_id", "po_line_id", "supplier_id", "category", "product",
            "order_date", "promised_delivery_date", "unit_price", "currency", "unit"]],
        on=["purchase_order_id", "po_line_id"], how="left", validate="many_to_one",
    )
    receipt_detail["delay_days"] = (
        receipt_detail["receipt_date"] - receipt_detail["promised_delivery_date"]
    ).dt.total_seconds().div(86400).clip(lower=0)
    receipt_detail["is_on_time"] = (
        receipt_detail["receipt_date"] <= receipt_detail["promised_delivery_date"]
    )
    receipt_detail["lead_time_days"] = (
        receipt_detail["receipt_date"] - receipt_detail["order_date"]
    ).dt.total_seconds().div(86400)

    inspection_detail = inspections.merge(
        receipts[["receipt_id", "purchase_order_id", "po_line_id", "quantity_received"]],
        on="receipt_id", how="left", validate="many_to_one",
    )
    inspection_detail = inspection_detail.merge(
        po[["purchase_order_id", "po_line_id", "supplier_id", "category", "product", "currency", "unit"]],
        on=["purchase_order_id", "po_line_id"], how="left", validate="many_to_one",
    )

    group_keys = ["supplier_id", "supplier_name", "country", "state", "district", "city",
                  "latitude", "longitude", "category", "product", "currency", "unit"]
    rows: list[dict[str, Any]] = []
    for keys, po_group in po.groupby(group_keys, dropna=False, sort=True):
        (supplier_id, supplier_name, country, state, district, city, latitude, longitude,
         category, product, currency, unit) = keys
        supplier_receipts = receipt_detail[
            (receipt_detail["supplier_id"] == supplier_id)
            & (receipt_detail["category"] == category)
            & (receipt_detail["product"] == product)
            & (receipt_detail["currency"] == currency)
            & (receipt_detail["unit"] == unit)
        ]
        supplier_inspections = inspection_detail[
            (inspection_detail["supplier_id"] == supplier_id)
            & (inspection_detail["category"] == category)
            & (inspection_detail["product"] == product)
            & (inspection_detail["currency"] == currency)
            & (inspection_detail["unit"] == unit)
        ]

        ordered = float(po_group["quantity_ordered"].sum())
        received = float(supplier_receipts["quantity_received"].sum())
        accepted = float(supplier_inspections["quantity_accepted"].sum())
        inspected = float(supplier_inspections["quantity_inspected"].sum())
        timely_receipts = supplier_receipts[supplier_receipts["is_on_time"]]
        received_on_time = float(timely_receipts["quantity_received"].sum())
        receipt_count = int(supplier_receipts["receipt_id"].nunique())
        delivered_po_lines = int(supplier_receipts[["purchase_order_id", "po_line_id"]].drop_duplicates().shape[0])
        weighted_price = (
            float((supplier_receipts["unit_price"] * supplier_receipts["quantity_received"]).sum() / received)
            if received > 0 else float("nan")
        )
        average_delay = (
            float((supplier_receipts["delay_days"] * supplier_receipts["quantity_received"]).sum() / received)
            if received > 0 else float("nan")
        )
        average_lead = (
            float((supplier_receipts["lead_time_days"] * supplier_receipts["quantity_received"]).sum() / received)
            if received > 0 else float("nan")
        )
        on_time_pct = 100 * received_on_time / received if received > 0 else float("nan")
        quality_pct = 100 * accepted / inspected if inspected > 0 else float("nan")
        rejection_pct = 100 * (inspected - accepted) / inspected if inspected > 0 else float("nan")

        rows.append({
            "supplier_id": supplier_id, "supplier_name": supplier_name,
            "country": country, "state": state, "district": district, "city": city,
            "latitude": latitude, "longitude": longitude,
            "category": category, "product": product, "currency": currency, "unit": unit,
            "purchase_order_count": int(po_group["purchase_order_id"].nunique()),
            "purchase_order_line_count": int(po_group[["purchase_order_id", "po_line_id"]].drop_duplicates().shape[0]),
            "receipt_count": receipt_count,
            "delivered_po_line_count": delivered_po_lines,
            "quality_inspection_count": int(supplier_inspections["inspection_id"].nunique()),
            "on_time_delivery_pct": round(on_time_pct, 2) if pd.notna(on_time_pct) else pd.NA,
            "delivery_score": round(on_time_pct, 2) if pd.notna(on_time_pct) else pd.NA,
            "quality_score": round(quality_pct, 2) if pd.notna(quality_pct) else pd.NA,
            "rejection_rate_pct": round(rejection_pct, 2) if pd.notna(rejection_pct) else pd.NA,
            "order_fill_rate_pct": round(100 * received / ordered, 2) if ordered > 0 else pd.NA,
            "average_delay_days": round(average_delay, 2) if pd.notna(average_delay) else pd.NA,
            "average_lead_time_days": round(average_lead, 2) if pd.notna(average_lead) else pd.NA,
            "historical_weighted_po_unit_price": round(weighted_price, 4) if pd.notna(weighted_price) else pd.NA,
            "total_quantity_ordered": round(ordered, 4),
            "total_quantity_received": round(received, 4),
            "total_quantity_inspected": round(inspected, 4),
            "inspection_coverage_pct": round(100 * inspected / received, 2) if received > 0 else pd.NA,
            "total_quantity_accepted": round(accepted, 4),
            "evidence_order_count": receipt_count,
            "evidence_level": "Low" if receipt_count < 5 else ("Moderate" if receipt_count < 20 else "Higher"),
            "data_source": "Buyer-provided supplier, PO, receipt and inspection records",
            "performance_method": "On-time and fill rates are received-quantity weighted; quality is accepted/inspected quantity.",
        })
    return pd.DataFrame(rows)


def prepare_market_price_data(frame: pd.DataFrame) -> pd.DataFrame:
    """Normalise AGMARKNET/eNAM-style daily mandi price exports."""
    if frame is None or frame.empty:
        raise ValueError("The market-price file is empty.")
    result = frame.copy()
    rename: dict[object, str] = {}
    for column in result.columns:
        key = _column_key(column)
        if key in _COLUMN_ALIASES:
            rename[column] = _COLUMN_ALIASES[key]
    result = result.rename(columns=rename)
    if "price_unit" not in result.columns:
        result["price_unit"] = "INR/quintal (verify source export)"
    required = ["arrival_date", "state", "district", "market", "commodity", "variety",
                "min_price", "modal_price", "max_price"]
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
    if ((result["min_price"] > result["modal_price"]) | (result["modal_price"] > result["max_price"])).any():
        raise ValueError("Prices must satisfy min_price <= modal_price <= max_price.")
    for column in ["state", "district", "market", "commodity", "variety", "price_unit"]:
        result[column] = _clean_text(result[column])
        if result[column].isna().any():
            raise ValueError(f"{column} contains blank values.")
    result["data_source"] = "AGMARKNET/eNAM user-supplied export"
    result["source_granularity"] = "Daily mandi market benchmark"
    return result.sort_values(["arrival_date", "state", "district", "market", "commodity"]).reset_index(drop=True)


def supplier_template() -> pd.DataFrame:
    return pd.DataFrame(columns=SUPPLIER_COLUMNS)


def purchase_order_template() -> pd.DataFrame:
    return pd.DataFrame(columns=PURCHASE_ORDER_COLUMNS)


def goods_receipt_template() -> pd.DataFrame:
    return pd.DataFrame(columns=GOODS_RECEIPT_COLUMNS)


def quality_inspection_template() -> pd.DataFrame:
    return pd.DataFrame(columns=QUALITY_INSPECTION_COLUMNS)


def market_price_template() -> pd.DataFrame:
    return pd.DataFrame(columns=MARKET_PRICE_COLUMNS)



def build_real_supplier_scorecard(tables: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Create scorecard-ready supplier/product records from customer transactions.

    Only delivery, observed quality, and relative PO price can be populated from
    the current four-table procurement model. Financial stability, ESG,
    certifications, capacity and risk remain missing until supported by their
    own verified source records.
    """
    metrics = derive_supplier_performance_from_tables(tables)
    if metrics.empty:
        return metrics

    result = metrics.copy()
    result["supplier_product_key"] = (
        result["supplier_id"].astype("string")
        + "|"
        + result["category"].astype("string")
        + "|"
        + result["product"].astype("string")
        + "|"
        + result["currency"].astype("string")
        + "|"
        + result["unit"].astype("string")
    )
    result["region"] = (
        result["country"].astype("string").fillna("")
        .where(result["country"].notna(), result["state"].astype("string").fillna(""))
    )
    result["region"] = result["region"].replace("", pd.NA).fillna("Location not supplied")
    result["price_competitiveness"] = pd.Series(pd.NA, index=result.index, dtype="Float64")
    result["price_comparison_group_count"] = 0
    result["price_comparison_status"] = "Not enough comparable suppliers"

    # Compare observed historical PO prices only within the same product,
    # currency and unit. This is a relative peer indicator, not a live quote.
    group_columns = ["category", "product", "currency", "unit"]
    for _, indices in result.groupby(group_columns, dropna=False).groups.items():
        group = result.loc[list(indices)]
        prices = pd.to_numeric(group["historical_weighted_po_unit_price"], errors="coerce")
        valid = prices.dropna()
        if len(valid) < 2:
            continue
        low, high = float(valid.min()), float(valid.max())
        result.loc[valid.index, "price_comparison_group_count"] = len(valid)
        if high == low:
            result.loc[valid.index, "price_comparison_status"] = "Comparable prices · no observed spread"
            # Equal observed prices are neutral, not a fabricated competitive win.
            result.loc[valid.index, "price_competitiveness"] = 50.0
        else:
            relative = ((high - valid) / (high - low) * 100).clip(0, 100)
            result.loc[valid.index, "price_competitiveness"] = relative.round(2)
            result.loc[valid.index, "price_comparison_status"] = "Relative historical PO price"

    # These columns intentionally remain null until a separately validated
    # source is onboarded. Never fill missing business evidence from demo values.
    for column in [
        "financial_stability",
        "sustainability_score",
        "certification_score",
        "risk_score",
        "geopolitical_risk",
        "climate_risk",
        "currency_risk",
        "regulatory_risk",
        "logistics_risk",
    ]:
        result[column] = pd.Series(pd.NA, index=result.index, dtype="Float64")

    result["risk_level"] = "Not assessed"
    result["supplier_profile"] = "Customer supplier"
    result["data_mode"] = "workspace"
    result["evidence_basis"] = (
        "Buyer-provided purchase orders, goods receipts and quality inspections"
    )
    return result.sort_values(
        ["supplier_name", "category", "product", "currency", "unit"]
    ).reset_index(drop=True)
