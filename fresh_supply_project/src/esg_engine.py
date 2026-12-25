from __future__ import annotations

import pandas as pd


def rank_sustainable_suppliers(
    frame: pd.DataFrame,
    environmental_weight: int = 60,
    minimum_esg_score: float = 0,
    maximum_carbon_kg_per_tonne: float | None = None,
    require_ethical_labour: bool = False,
    top_n: int = 20,
) -> pd.DataFrame:
    """Rank suppliers on transparent environmental and ethical indicators.

    All input indicators are synthetic in this academic prototype. Carbon
    performance is min-max normalised within the supplied comparison group.
    """
    if not 0 <= int(environmental_weight) <= 100:
        raise ValueError("Environmental weight must be between 0 and 100.")
    if not 0 <= float(minimum_esg_score) <= 100:
        raise ValueError("Minimum ESG score must be between 0 and 100.")
    if top_n < 1:
        raise ValueError("top_n must be at least 1.")

    required = {
        "sustainability_score",
        "carbon_kg_per_tonne",
        "ethical_labour_verified",
        "certification_score",
    }
    missing = required - set(frame.columns)
    if missing:
        raise ValueError(f"Missing ESG fields: {', '.join(sorted(missing))}")

    result = frame.copy()
    if result.empty:
        for column in ["carbon_performance_score", "environmental_score", "ethical_score", "esg_score", "esg_rank"]:
            result[column] = pd.Series(dtype=float if column != "esg_rank" else int)
        return result

    carbon = pd.to_numeric(result["carbon_kg_per_tonne"], errors="coerce")
    low, high = float(carbon.min()), float(carbon.max())
    if pd.isna(low) or pd.isna(high):
        raise ValueError("Carbon intensity values must be numeric.")
    if high == low:
        result["carbon_performance_score"] = 100.0
    else:
        result["carbon_performance_score"] = ((high - carbon) / (high - low) * 100).clip(0, 100)

    result["environmental_score"] = (
        pd.to_numeric(result["sustainability_score"], errors="coerce") * 0.70
        + result["carbon_performance_score"] * 0.30
    ).round(2)
    result["ethical_score"] = (
        pd.to_numeric(result["ethical_labour_verified"], errors="coerce").fillna(0).clip(0, 1) * 70
        + pd.to_numeric(result["certification_score"], errors="coerce").fillna(0).clip(0, 100) * 0.30
    ).round(2)

    ethical_weight = 100 - int(environmental_weight)
    result["esg_score"] = (
        result["environmental_score"] * (int(environmental_weight) / 100)
        + result["ethical_score"] * (ethical_weight / 100)
    ).round(2)

    eligible = result[result["esg_score"] >= float(minimum_esg_score)].copy()
    if maximum_carbon_kg_per_tonne is not None:
        eligible = eligible[
            pd.to_numeric(eligible["carbon_kg_per_tonne"], errors="coerce")
            <= float(maximum_carbon_kg_per_tonne)
        ]
    if require_ethical_labour:
        eligible = eligible[pd.to_numeric(eligible["ethical_labour_verified"], errors="coerce").eq(1)]

    eligible = eligible.sort_values(
        ["esg_score", "environmental_score", "ethical_score", "supplier_id"] if "supplier_id" in eligible else
        ["esg_score", "environmental_score", "ethical_score"],
        ascending=[False, False, False, True] if "supplier_id" in eligible else [False, False, False],
    ).copy()
    eligible["esg_rank"] = range(1, len(eligible) + 1)
    return eligible.head(max(1, int(top_n)))
