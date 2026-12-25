import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd

from src.data_generator import generate_suppliers
from src.live_intelligence import (
    build_alert_register,
    enrich_weather_with_suppliers,
    fetch_weather_signals,
    match_disruptions_to_suppliers,
)
from src.predictive_risk import (
    build_predictive_risk_demo,
    generate_phase3_validation_history,
    load_phase3_validation_history,
)


def test_phase3_history_is_a_separate_longitudinal_supplier_universe():
    history = generate_phase3_validation_history()
    core_ids = set(generate_suppliers(120, seed=42)["supplier_id"])
    validation_ids = set(history["supplier_id"])

    assert len(validation_ids) == 120
    assert len(history) == 120 * 15
    assert validation_ids.isdisjoint(core_ids)
    assert history.groupby("supplier_id")["period_index"].nunique().eq(15).all()
    assert history["deterioration_90d"].isin([0, 1]).all()


def test_committed_phase3_history_is_available_and_separate():
    history = load_phase3_validation_history()

    assert len(history) == 1800
    assert history["supplier_id"].nunique() == 120
    assert history["supplier_id"].str.startswith("VAL-").all()
    assert history.groupby("supplier_id")["period_index"].nunique().eq(15).all()


def test_phase3_history_can_be_loaded_from_a_separate_csv(tmp_path):
    history = generate_phase3_validation_history()
    path = tmp_path / "phase3_validation_history.csv"
    history.to_csv(path, index=False)

    loaded = load_phase3_validation_history(path)

    assert len(loaded) == 1800
    assert loaded["supplier_id"].nunique() == 120
    assert loaded["supplier_id"].str.startswith("VAL-").all()
    assert loaded.groupby("supplier_id")["period_index"].nunique().eq(15).all()


def test_predictive_model_uses_supplier_level_holdout_and_returns_probabilities():
    demo = build_predictive_risk_demo()
    metrics = demo["holdout_metrics"]
    predictions = demo["latest_predictions"]

    assert metrics["train_suppliers"] == 90
    assert metrics["test_suppliers"] == 30
    assert 0 <= metrics["roc_auc"] <= 1
    assert 0 <= metrics["precision"] <= 1
    assert 0 <= metrics["recall"] <= 1
    assert len(predictions) == 120
    assert predictions["deterioration_probability_90d"].between(0, 1).all()
    assert predictions["risk_band"].isin(["Low", "Medium", "High"]).all()
    assert predictions["supplier_id"].str.startswith("VAL-").all()


def test_headline_matching_uses_event_text_not_publisher_country():
    suppliers = pd.DataFrame([
        {"supplier_id": "SUP-1", "supplier_name": "Kenya Tomato Farms", "country": "Kenya", "region": "Africa", "category": "Vegetables"},
        {"supplier_id": "SUP-2", "supplier_name": "Kenya Fish Co", "country": "Kenya", "region": "Africa", "category": "Fish"},
        {"supplier_id": "SUP-3", "supplier_name": "India Tomato Growers", "country": "India", "region": "Asia", "category": "Vegetables"},
    ])
    articles = pd.DataFrame([
        {"title": "Floods damage tomato farms in Kenya", "sourcecountry": "US", "attention": "Watch", "seendate": "2026-12-25", "domain": "example.com", "url": "https://example.com/kenya"},
        {"title": "New logistics policy announced", "sourcecountry": "KE", "attention": "Monitor", "seendate": "2026-12-25", "domain": "example.com", "url": "https://example.com/policy"},
    ])
    matched = match_disruptions_to_suppliers(articles, suppliers)

    assert int(matched.iloc[0]["matched_supplier_count"]) == 1
    assert matched.iloc[0]["matched_supplier_names"] == "Kenya Tomato Farms"
    assert int(matched.iloc[1]["matched_supplier_count"]) == 0


def test_weather_forecast_parsing_and_supplier_linkage(monkeypatch):
    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return [
                {
                    "current": {"temperature_2m": 28.4},
                    "daily": {
                        "time": ["2026-12-26", "2026-12-27", "2026-12-28"],
                        "weather_code": [61, 65, 3],
                        "precipitation_sum": [8.0, 62.0, 2.0],
                        "precipitation_probability_max": [60, 90, 10],
                        "wind_speed_10m_max": [22, 34, 12],
                    },
                }
            ]

    monkeypatch.setattr("src.live_intelligence.requests.get", lambda *args, **kwargs: FakeResponse())
    weather = fetch_weather_signals(["Kenya"])
    suppliers = pd.DataFrame([
        {"supplier_id": "SUP-1", "supplier_name": "Kenya Tomato Farms", "country": "Kenya"},
        {"supplier_id": "SUP-2", "supplier_name": "Kenya Fish Co", "country": "Kenya"},
    ])
    linked = enrich_weather_with_suppliers(weather, suppliers)

    assert len(linked) == 1
    assert linked.iloc[0]["attention"] == "High attention"
    assert linked.iloc[0]["supplier_count"] == 2
    assert "Kenya Tomato Farms" in linked.iloc[0]["supplier_names"]
    alerts = build_alert_register(pd.DataFrame(), linked)
    assert len(alerts) == 1
    assert alerts.iloc[0]["alert_type"] == "Weather forecast"

    monitor_weather = linked.copy()
    monitor_weather["attention"] = "Monitor"
    assert build_alert_register(pd.DataFrame(), monitor_weather).empty
