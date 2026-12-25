from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .data_generator import generate_suppliers

FEATURE_COLUMNS = [
    "financial_stability", "delivery_score", "on_time_delivery_pct",
    "avg_delay_days", "rejection_rate_pct", "risk_score",
    "financial_stability_change_2m", "delivery_score_change_2m",
    "on_time_delivery_pct_change_2m", "avg_delay_days_change_2m",
    "rejection_rate_pct_change_2m", "risk_score_change_2m",
]
HISTORY_MONTHS = 15
LATEST_PERIOD_INDEX = 11
PHASE3_SEED = 20261226


def generate_phase3_validation_history(
    n_suppliers: int = 120,
    months: int = HISTORY_MONTHS,
    seed: int = PHASE3_SEED,
) -> pd.DataFrame:
    """Create a separate synthetic longitudinal validation panel.

    This universe is generated independently from the main procurement file.
    It is used only to demonstrate time-series modelling and holdout evaluation.
    """
    if n_suppliers < 40:
        raise ValueError("The validation panel requires at least 40 suppliers.")
    if months < 6:
        raise ValueError("At least six months are required for a 90-day horizon.")

    rng = np.random.default_rng(seed)
    suppliers = generate_suppliers(n_suppliers, seed=seed + 101).copy()
    suppliers["supplier_id"] = [f"VAL-{i + 1:04d}" for i in range(len(suppliers))]
    rows: list[dict[str, Any]] = []

    for _, supplier in suppliers.iterrows():
        base_financial = float(supplier["financial_stability"])
        base_delivery = float(supplier["delivery_score"])
        base_on_time = float(supplier["on_time_delivery_pct"])
        base_delay = float(supplier["avg_delay_days"])
        base_rejection = float(supplier["rejection_rate_pct"])
        base_risk = float(supplier["risk_score"])

        exposure = np.clip(
            0.42 * base_risk / 100
            + 0.33 * (100 - base_financial) / 100
            + 0.25 * (100 - base_on_time) / 100,
            0.05, 0.95,
        )
        latent_drift = float(np.clip(0.25 + exposure * 2.1 + rng.normal(0, 0.42), 0.05, 2.8))
        onset = int(rng.integers(3, max(4, months - 3)))
        accelerating = float(rng.uniform(0.75, 1.35))
        meta = supplier.to_dict()

        for month in range(months):
            active_months = max(0, month - onset)
            drift = latent_drift * active_months * accelerating
            financial = np.clip(base_financial - drift * 0.82 + rng.normal(0, 2.1), 0, 100)
            delivery = np.clip(base_delivery - drift * 0.68 + rng.normal(0, 2.4), 0, 100)
            on_time = np.clip(base_on_time - drift * 0.78 + rng.normal(0, 2.1), 0, 100)
            delay = np.clip(base_delay + drift * 0.12 + rng.normal(0, 0.10), 0, 10)
            rejection = np.clip(base_rejection + drift * 0.055 + rng.normal(0, 0.07), 0, 30)
            risk = np.clip(base_risk + drift * 0.96 + rng.normal(0, 1.9), 0, 100)

            rows.append({
                "supplier_id": meta["supplier_id"],
                "supplier_name": meta["supplier_name"],
                "supplier_profile": meta["supplier_profile"],
                "country": meta["country"],
                "region": meta["region"],
                "category": meta["category"],
                "product": meta["product"],
                "period_index": month,
                "period_label": f"Period {month + 1:02d}",
                "financial_stability": round(float(financial), 2),
                "delivery_score": round(float(delivery), 2),
                "on_time_delivery_pct": round(float(on_time), 2),
                "avg_delay_days": round(float(delay), 3),
                "rejection_rate_pct": round(float(rejection), 3),
                "risk_score": round(float(risk), 2),
                "data_source": "Synthetic Phase 3 validation panel",
            })

    history = pd.DataFrame(rows).sort_values(["supplier_id", "period_index"]).reset_index(drop=True)
    for column in [
        "financial_stability", "delivery_score", "on_time_delivery_pct",
        "avg_delay_days", "rejection_rate_pct", "risk_score",
    ]:
        history[f"{column}_change_2m"] = history.groupby("supplier_id")[column].diff(2).fillna(0)

    history["deterioration_90d"] = 0
    metric_columns = [
        "financial_stability", "delivery_score", "on_time_delivery_pct",
        "avg_delay_days", "rejection_rate_pct", "risk_score",
    ]
    for _, group in history.groupby("supplier_id", sort=False):
        indices = group.index.to_list()
        values = group[metric_columns].to_numpy(dtype=float)
        for local_index, row_index in enumerate(indices):
            future = values[local_index + 1 : local_index + 4]
            if len(future) < 3:
                continue
            current = values[local_index]
            deteriorates = (
                (future[:, 5].max() - current[5] >= 4.0)
                or (current[0] - future[:, 0].min() >= 3.2)
                or (current[1] - future[:, 1].min() >= 3.2)
                or (future[:, 3].max() - current[3] >= 0.45)
            )
            history.loc[row_index, "deterioration_90d"] = int(deteriorates)

    return history


def load_phase3_validation_history(path: str | Path | None = None) -> pd.DataFrame:
    """Load the separately stored validation panel, or generate a reproducible fallback."""
    source = Path(path) if path else Path(__file__).resolve().parents[1] / "data" / "phase3_validation_history.csv"
    if not source.exists():
        return generate_phase3_validation_history()
    history = pd.read_csv(source)
    required = {
        "supplier_id", "supplier_name", "period_index", "financial_stability",
        "delivery_score", "on_time_delivery_pct", "avg_delay_days",
        "rejection_rate_pct", "risk_score", "deterioration_90d",
        *FEATURE_COLUMNS,
    }
    missing = required.difference(history.columns)
    if missing:
        raise ValueError(f"Phase 3 validation file is missing required fields: {sorted(missing)}")
    if not history["supplier_id"].astype(str).str.startswith("VAL-").all():
        raise ValueError("Phase 3 validation supplier IDs must use the VAL- prefix.")
    if history["supplier_id"].nunique() != 120 or len(history) != 120 * HISTORY_MONTHS:
        raise ValueError("Phase 3 validation file must contain 120 suppliers with 15 periods each.")
    return history.sort_values(["supplier_id", "period_index"]).reset_index(drop=True)


def build_predictive_risk_demo(
    seed: int = PHASE3_SEED,
    history: pd.DataFrame | None = None,
) -> dict[str, Any]:
    """Train and evaluate an interpretable model using supplier-level holdout."""
    if history is None:
        history = load_phase3_validation_history()
    else:
        history = history.copy()

    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import accuracy_score, precision_score, recall_score, roc_auc_score
    from sklearn.model_selection import GroupShuffleSplit
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import StandardScaler
    eligible = history[history["period_index"] <= HISTORY_MONTHS - 4].copy()
    X = eligible[FEATURE_COLUMNS].astype(float)
    y = eligible["deterioration_90d"].astype(int)
    groups = eligible["supplier_id"]

    splitter = GroupShuffleSplit(n_splits=1, test_size=0.25, random_state=42)
    train_idx, test_idx = next(splitter.split(X, y, groups=groups))
    X_train, X_test = X.iloc[train_idx], X.iloc[test_idx]
    y_train, y_test = y.iloc[train_idx], y.iloc[test_idx]
    if y_train.nunique() < 2 or y_test.nunique() < 2:
        raise RuntimeError("The synthetic validation split did not contain both outcome classes.")

    model = Pipeline([
        ("scale", StandardScaler()),
        ("classifier", LogisticRegression(max_iter=1500, class_weight="balanced", random_state=42)),
    ])
    model.fit(X_train, y_train)
    test_probability = model.predict_proba(X_test)[:, 1]
    test_prediction = (test_probability >= 0.50).astype(int)

    metrics = {
        "roc_auc": float(roc_auc_score(y_test, test_probability)),
        "accuracy": float(accuracy_score(y_test, test_prediction)),
        "precision": float(precision_score(y_test, test_prediction, zero_division=0)),
        "recall": float(recall_score(y_test, test_prediction, zero_division=0)),
        "train_observations": int(len(train_idx)),
        "test_observations": int(len(test_idx)),
        "train_suppliers": int(groups.iloc[train_idx].nunique()),
        "test_suppliers": int(groups.iloc[test_idx].nunique()),
        "positive_rate_test": float(y_test.mean()),
    }

    latest = history[history["period_index"].eq(LATEST_PERIOD_INDEX)].copy()
    latest["deterioration_probability_90d"] = model.predict_proba(latest[FEATURE_COLUMNS].astype(float))[:, 1]
    latest["deterioration_probability_pct"] = (latest["deterioration_probability_90d"] * 100).round(1)
    latest["risk_band"] = pd.cut(
        latest["deterioration_probability_90d"],
        bins=[-0.001, 0.35, 0.65, 1.001],
        labels=["Low", "Medium", "High"],
    ).astype(str)
    latest = latest.sort_values(
        ["deterioration_probability_90d", "supplier_id"], ascending=[False, True]
    ).reset_index(drop=True)

    coefficients = model.named_steps["classifier"].coef_[0]
    feature_table = pd.DataFrame({
        "feature": FEATURE_COLUMNS,
        "standardised_coefficient": coefficients,
        "absolute_influence": np.abs(coefficients),
    }).sort_values("absolute_influence", ascending=False)

    return {
        "history": history,
        "latest_predictions": latest,
        "holdout_metrics": metrics,
        "feature_influence": feature_table,
        "model_name": "Standardised logistic regression",
        "horizon_months": 3,
        "target_definition": (
            "A deterioration event within the next three periods: risk exposure rises by at least 4 points, "
            "financial stability or delivery falls by at least 3.2 points, or average delay rises by at least 0.45 days."
        ),
    }
