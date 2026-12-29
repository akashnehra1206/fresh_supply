from __future__ import annotations
import pandas as pd

DEFAULT_WEIGHTS = {
    "quality_score": 25,
    "delivery_score": 25,
    "financial_stability": 15,
    "price_competitiveness": 15,
    "sustainability_score": 10,
    "certification_score": 10,
}
DIMENSION_LABELS = {
    "quality_score": "Quality",
    "delivery_score": "Delivery performance",
    "financial_stability": "Financial stability",
    "price_competitiveness": "Price competitiveness",
    "sustainability_score": "Sustainability",
    "certification_score": "Certifications",
}

def validate_weights(weights: dict) -> None:
    if set(weights) != set(DEFAULT_WEIGHTS):
        raise ValueError("Exactly six scorecard dimensions are required.")
    if any(float(v) < 0 for v in weights.values()):
        raise ValueError("Weights cannot be negative.")
    if abs(sum(float(v) for v in weights.values()) - 100) > 0.01:
        raise ValueError("Weights must total 100.")

def calculate_scores(df: pd.DataFrame, weights: dict | None = None) -> pd.DataFrame:
    weights = weights or DEFAULT_WEIGHTS
    validate_weights(weights)
    result = df.copy()
    result["composite_score"] = sum(
        result[column].astype(float) * (float(weight) / 100)
        for column, weight in weights.items()
    ).round(2)
    result["rank"] = result["composite_score"].rank(method="min", ascending=False).astype(int)
    return result.sort_values(["composite_score", "supplier_id"], ascending=[False, True])

def calculate_risk_level(df: pd.DataFrame) -> pd.DataFrame:
    result = df.copy()
    result["risk_level"] = result["risk_score"].apply(
        lambda x: "High" if x >= 65 else ("Medium" if x >= 40 else "Low")
    )
    return result


def calculate_evidence_aware_scores(
    df: pd.DataFrame,
    weights: dict | None = None,
    *,
    minimum_evidence_weight: float = 50.0,
) -> pd.DataFrame:
    """Score suppliers only on dimensions supported by observed evidence.

    Missing dimensions are excluded from the weighted denominator, not treated
    as zero. A row is rankable only when the configured weight represented by
    observed dimensions reaches the minimum evidence threshold.
    """
    weights = weights or DEFAULT_WEIGHTS
    validate_weights(weights)
    threshold = float(minimum_evidence_weight)
    if not 1 <= threshold <= 100:
        raise ValueError("minimum_evidence_weight must be between 1 and 100.")

    result = df.copy()
    observed: dict[str, pd.Series] = {}
    for column in weights:
        values = (
            pd.to_numeric(result[column], errors="coerce")
            if column in result.columns
            else pd.Series(pd.NA, index=result.index, dtype="Float64")
        )
        invalid = values.notna() & ~values.between(0, 100)
        if invalid.any():
            raise ValueError(f"{column} must contain values between 0 and 100.")
        observed[column] = values.astype("Float64")

    evidence_weight = pd.Series(0.0, index=result.index)
    weighted_total = pd.Series(0.0, index=result.index)
    dimension_count = pd.Series(0, index=result.index, dtype="int64")

    for column, weight in weights.items():
        values = observed[column]
        available = values.notna()
        evidence_weight = evidence_weight + available.astype(float) * float(weight)
        weighted_total = weighted_total + values.fillna(0).astype(float) * (float(weight) / 100)
        dimension_count = dimension_count + available.astype("int64")

    result["score_coverage_pct"] = evidence_weight.round(2)
    result["score_dimension_count"] = dimension_count
    rankable = evidence_weight.ge(threshold) & evidence_weight.gt(0)
    composite = pd.Series(pd.NA, index=result.index, dtype="Float64")
    composite.loc[rankable] = (
        weighted_total.loc[rankable] / (evidence_weight.loc[rankable] / 100)
    ).round(2)
    result["composite_score"] = composite

    result["score_status"] = "Insufficient evidence"
    result.loc[rankable & evidence_weight.lt(100), "score_status"] = "Provisional · partial evidence"
    result.loc[rankable & evidence_weight.ge(100), "score_status"] = "Full scorecard coverage"

    result["rank"] = pd.Series(pd.NA, index=result.index, dtype="Int64")
    if rankable.any():
        ranked = composite.loc[rankable].rank(method="min", ascending=False).astype("Int64")
        result.loc[ranked.index, "rank"] = ranked

    tie_breaker = "supplier_product_key" if "supplier_product_key" in result.columns else (
        "supplier_id" if "supplier_id" in result.columns else None
    )
    sort_columns = ["composite_score"] + ([tie_breaker] if tie_breaker else [])
    ascending = [False] + ([True] if tie_breaker else [])
    return result.sort_values(sort_columns, ascending=ascending, na_position="last")
