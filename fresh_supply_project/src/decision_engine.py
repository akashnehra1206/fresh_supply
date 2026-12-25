from __future__ import annotations

from typing import Any

import pandas as pd


def recommend_suppliers(
    frame: pd.DataFrame,
    category: str,
    product: str | None = None,
    risk_ceiling: float = 100,
    min_quality: float = 0,
    min_delivery: float = 0,
    require_food_safety: bool = False,
    require_ethical_labour: bool = False,
    top_n: int = 5,
    required_monthly_volume_tonnes: float | None = None,
    max_unit_price_usd_per_kg: float | None = None,
    min_cold_chain_score: float | None = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Create an explainable shortlist using the active composite score and buyer gates."""
    if category not in set(frame["category"].dropna().astype(str)):
        return frame.iloc[0:0].copy(), {"eligible_count": 0, "excluded_count": len(frame), "criteria": {}}

    eligible = frame[frame["category"].eq(category)].copy()
    if product:
        eligible = eligible[eligible["product"].eq(product)]
    filters = {
        "risk_score": ("le", float(risk_ceiling)),
        "quality_score": ("ge", float(min_quality)),
        "delivery_score": ("ge", float(min_delivery)),
    }
    before = len(eligible)
    for column, (operator, threshold) in filters.items():
        if column not in eligible:
            continue
        if operator == "le":
            eligible = eligible[eligible[column].astype(float) <= threshold]
        else:
            eligible = eligible[eligible[column].astype(float) >= threshold]

    if require_food_safety and "food_safety_verified" in eligible:
        eligible = eligible[eligible["food_safety_verified"].astype(int).eq(1)]
    if require_ethical_labour and "ethical_labour_verified" in eligible:
        eligible = eligible[eligible["ethical_labour_verified"].astype(int).eq(1)]

    if required_monthly_volume_tonnes is not None:
        required_volume = float(required_monthly_volume_tonnes)
        if required_volume < 0:
            raise ValueError("Required monthly volume cannot be negative.")
        if "monthly_capacity_tonnes" in eligible:
            eligible = eligible[eligible["monthly_capacity_tonnes"].astype(float) >= required_volume]
        if "minimum_order_tonnes" in eligible:
            eligible = eligible[eligible["minimum_order_tonnes"].astype(float) <= required_volume]

    if max_unit_price_usd_per_kg is not None:
        price_ceiling = float(max_unit_price_usd_per_kg)
        if price_ceiling <= 0:
            raise ValueError("Maximum indicative unit price must be greater than zero.")
        if "estimated_unit_price_usd_per_kg" in eligible:
            eligible = eligible[eligible["estimated_unit_price_usd_per_kg"].astype(float) <= price_ceiling]

    if min_cold_chain_score is not None and "cold_chain_score" in eligible:
        eligible = eligible[eligible["cold_chain_score"].astype(float) >= float(min_cold_chain_score)]

    eligible = eligible.sort_values(["composite_score", "risk_score", "supplier_id"], ascending=[False, True, True]).copy()
    notes = []
    for _, row in eligible.iterrows():
        strengths = []
        if float(row["quality_score"]) >= 85:
            strengths.append("strong quality")
        if float(row["delivery_score"]) >= 85:
            strengths.append("strong delivery")
        if float(row["price_competitiveness"]) >= 75:
            strengths.append("price competitive")
        if float(row["sustainability_score"]) >= 80:
            strengths.append("strong sustainability")
        if float(row["risk_score"]) >= 40:
            strengths.append("risk review needed")
        if int(row.get("food_safety_verified", 0)) != 1:
            strengths.append("food-safety evidence gap")
        if int(row.get("ethical_labour_verified", 0)) != 1:
            strengths.append("ethical-labour evidence gap")
        notes.append("; ".join(strengths) if strengths else "No standout threshold flag; review the full profile.")
    eligible["selection_notes"] = notes
    eligible["shortlist_position"] = range(1, len(eligible) + 1)
    criteria = {
        "category": category,
        "product": product or "All products",
        "maximum_risk_score": float(risk_ceiling),
        "minimum_quality_score": float(min_quality),
        "minimum_delivery_score": float(min_delivery),
        "require_food_safety_indicator": bool(require_food_safety),
        "require_ethical_labour_indicator": bool(require_ethical_labour),
        "required_monthly_volume_tonnes": required_monthly_volume_tonnes,
        "maximum_indicative_unit_price_usd_per_kg": max_unit_price_usd_per_kg,
        "minimum_cold_chain_score": min_cold_chain_score,
    }
    summary = {
        "eligible_count": int(len(eligible)),
        "excluded_count": int(max(0, before - len(eligible))),
        "category_count_before_gates": int(before),
        "criteria": criteria,
        "decision_rule": "Eligible suppliers are ordered by the current six-dimension composite score, then lower risk score.",
    }
    return eligible.head(max(1, int(top_n))), summary


def assess_perishability(
    frame: pd.DataFrame,
    category: str,
    product: str | None,
    daily_demand_units: float,
    shelf_life_days_at_dispatch: float,
    transit_days: float,
    target_cover_days: float,
    top_n: int = 12,
    cold_chain_penalty_max_days: float = 2.0,
) -> pd.DataFrame:
    """Assess a buyer-defined shelf-life and demand plan using synthetic supplier operations.

    No demand history or actual shelf-life data is available in the prototype. All
    planning inputs are explicit user assumptions; average delay and on-time rates
    are synthetic supplier fields, not validated service-level history.
    """
    candidates = frame[frame["category"].eq(category)].copy()
    if product:
        candidates = candidates[candidates["product"].eq(product)]
    if candidates.empty:
        return candidates
    if float(cold_chain_penalty_max_days) < 0:
        raise ValueError("Cold-chain penalty cannot be negative.")

    candidates["expected_arrival_days"] = float(transit_days) + candidates["avg_delay_days"].astype(float)
    # The cold-chain score is only a synthetic handling proxy. The user controls
    # the maximum quality-loss allowance; this is a scenario adjustment, not a
    # measured temperature excursion or scientifically calibrated shelf-life model.
    cold_chain_score = candidates["cold_chain_score"].astype(float).clip(0, 100)
    candidates["cold_chain_penalty_days"] = (
        float(cold_chain_penalty_max_days) * (1 - cold_chain_score / 100)
    ).round(2)
    candidates["remaining_shelf_life_at_receipt_days"] = (
        float(shelf_life_days_at_dispatch)
        - candidates["expected_arrival_days"]
        - candidates["cold_chain_penalty_days"]
    )
    candidates["freshness_buffer_days"] = (
        candidates["remaining_shelf_life_at_receipt_days"] - float(target_cover_days)
    )
    candidates["freshness_status"] = candidates["freshness_buffer_days"].apply(
        lambda x: "Infeasible" if x < 0 else ("Tight" if x < 2 else "Viable")
    )
    candidates["estimated_cover_units"] = (
        candidates["remaining_shelf_life_at_receipt_days"].clip(lower=0) * float(daily_demand_units)
    ).round(0)
    candidates["target_cover_units"] = (float(target_cover_days) * float(daily_demand_units))
    candidates["cover_gap_units"] = (
        candidates["target_cover_units"] - candidates["estimated_cover_units"]
    ).clip(lower=0).round(0)
    candidates["delivery_reliability_pct"] = candidates["on_time_delivery_pct"].astype(float)
    # A transparent rule-based suitability indicator, not a trained prediction.
    candidates["planning_priority_score"] = (
        candidates["composite_score"].astype(float) * 0.45
        + candidates["delivery_score"].astype(float) * 0.25
        + (100 - candidates["risk_score"].astype(float)) * 0.15
        + candidates["freshness_buffer_days"].clip(lower=0).div(max(float(shelf_life_days_at_dispatch), 1)).mul(100).clip(upper=100) * 0.15
    ).round(2)
    candidates["_status_order"] = candidates["freshness_status"].map(
        {"Viable": 0, "Tight": 1, "Infeasible": 2}
    )
    return (
        candidates.sort_values(
            ["_status_order", "planning_priority_score", "freshness_buffer_days"],
            ascending=[True, False, False],
        )
        .drop(columns=["_status_order"])
        .head(max(1, int(top_n)))
    )


def build_risk_watchlist(
    frame: pd.DataFrame,
    risk_threshold: float = 40,
    min_on_time_pct: float = 80,
    max_avg_delay_days: float = 2,
) -> pd.DataFrame:
    """Create rule-based review flags; this is not a predictive risk model."""
    rows: list[dict[str, Any]] = []
    for _, row in frame.iterrows():
        flags = []
        if float(row.get("risk_score", 0)) >= risk_threshold:
            flags.append(f"Risk score {float(row['risk_score']):.1f} is at/above {risk_threshold:.0f}")
        if float(row.get("on_time_delivery_pct", 100)) < min_on_time_pct:
            flags.append(f"On-time indicator below {min_on_time_pct:.0f}%")
        if float(row.get("avg_delay_days", 0)) > max_avg_delay_days:
            flags.append(f"Average delay indicator above {max_avg_delay_days:.1f} days")
        if int(row.get("food_safety_verified", 1)) != 1:
            flags.append("Food-safety indicator is not positive")
        if int(row.get("ethical_labour_verified", 1)) != 1:
            flags.append("Ethical-labour indicator is not positive")
        if not flags:
            continue
        severity = "High" if float(row.get("risk_score", 0)) >= 65 or int(row.get("food_safety_verified", 1)) != 1 else (
            "Medium" if float(row.get("risk_score", 0)) >= risk_threshold or float(row.get("on_time_delivery_pct", 100)) < min_on_time_pct else "Review"
        )
        rows.append({
            "supplier_id": row.get("supplier_id"),
            "supplier_name": row.get("supplier_name"),
            "country": row.get("country"),
            "category": row.get("category"),
            "composite_score": row.get("composite_score"),
            "risk_score": row.get("risk_score"),
            "risk_level": row.get("risk_level"),
            "severity": severity,
            "review_flags": " • ".join(flags),
            "on_time_delivery_pct": row.get("on_time_delivery_pct"),
            "avg_delay_days": row.get("avg_delay_days"),
        })
    if not rows:
        return pd.DataFrame(columns=[
            "supplier_id", "supplier_name", "country", "category", "composite_score",
            "risk_score", "risk_level", "severity", "review_flags",
            "on_time_delivery_pct", "avg_delay_days",
        ])
    result = pd.DataFrame(rows)
    return result.sort_values(["severity", "risk_score"], ascending=[True, False])


def build_award_pack(shortlist: pd.DataFrame, criteria: dict[str, Any], planner_inputs: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build a traceable recommendation pack; never constitutes an award approval."""
    preferred = shortlist.head(3).copy()
    return {
        "decision_type": "Supplier shortlist recommendation",
        "award_authorised": False,
        "criteria": criteria,
        "planner_inputs": planner_inputs or {},
        "recommended_supplier_ids": preferred.get("supplier_id", pd.Series(dtype=str)).astype(str).tolist(),
        "recommended_supplier_names": preferred.get("supplier_name", pd.Series(dtype=str)).astype(str).tolist(),
        "evidence": preferred.to_dict(orient="records"),
        "required_human_checks": [
            "Validate supplier identity and current legal standing.",
            "Verify certification authenticity, scope and expiry dates.",
            "Confirm product specification, capacity and commercial quotations.",
            "Validate food-safety, traceability, cold-chain and delivery arrangements.",
            "Review contract terms, insurance, payment terms and contingency coverage.",
        ],
        "data_limitations": [
            "Supplier records and operating indicators in this prototype are synthetic.",
            "This output is a shortlist for human review, not a purchase order or supplier award.",
        ],
    }
