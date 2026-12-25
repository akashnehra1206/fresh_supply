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
