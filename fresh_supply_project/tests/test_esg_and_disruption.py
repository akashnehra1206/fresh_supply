import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd
import pytest

from src.data_generator import generate_suppliers
from src.scoring import DEFAULT_WEIGHTS, calculate_scores
from src.esg_engine import rank_sustainable_suppliers
from src.disruption_monitor import classify_attention, fetch_disruption_articles


def test_esg_ranking_creates_separate_environmental_and_ethical_scores():
    frame = calculate_scores(generate_suppliers(120, 42), DEFAULT_WEIGHTS)
    ranked = rank_sustainable_suppliers(frame, environmental_weight=60, top_n=30)
    assert len(ranked) == 30
    assert ranked["esg_rank"].tolist() == list(range(1, 31))
    assert ranked["esg_score"].between(0, 100).all()
    assert ranked["environmental_score"].between(0, 100).all()
    assert ranked["ethical_score"].between(0, 100).all()
    assert ranked["esg_score"].is_monotonic_decreasing


def test_esg_ranking_can_require_ethical_labour_and_carbon_ceiling():
    frame = calculate_scores(generate_suppliers(120, 42), DEFAULT_WEIGHTS)
    ranked = rank_sustainable_suppliers(
        frame,
        minimum_esg_score=40,
        maximum_carbon_kg_per_tonne=70,
        require_ethical_labour=True,
        top_n=100,
    )
    assert (ranked["ethical_labour_verified"] == 1).all()
    assert (ranked["carbon_kg_per_tonne"] <= 70).all()
    assert (ranked["esg_score"] >= 40).all()


def test_esg_weights_change_overall_esg_result():
    frame = calculate_scores(generate_suppliers(120, 42), DEFAULT_WEIGHTS)
    environment_first = rank_sustainable_suppliers(frame, environmental_weight=80, top_n=120)
    ethics_first = rank_sustainable_suppliers(frame, environmental_weight=20, top_n=120)
    merged = environment_first[["supplier_id", "esg_score"]].merge(
        ethics_first[["supplier_id", "esg_score"]], on="supplier_id", suffixes=("_env", "_ethics")
    )
    assert (merged["esg_score_env"] != merged["esg_score_ethics"]).any()


def test_disruption_attention_uses_headline_keywords_only():
    assert classify_attention("Port closure disrupts shipments after strike") == "High attention"
    assert classify_attention("Flood warning issued for coastal farms") == "Watch"
    assert classify_attention("New regional agriculture policy announced") == "Monitor"


def test_disruption_feed_parses_articles_and_deduplicates(monkeypatch):
    class FakeResponse:
        headers = {"content-type": "application/json"}
        text = ""

        def raise_for_status(self):
            return None

        def json(self):
            return {
                "articles": [
                    {
                        "title": "Port closure affects shipping",
                        "url": "https://example.com/story",
                        "domain": "example.com",
                        "seendate": "20261225T120000Z",
                        "sourcecountry": "US",
                    },
                    {
                        "title": "Port closure affects shipping",
                        "url": "https://example.com/story",
                        "domain": "example.com",
                        "seendate": "20261225T120000Z",
                        "sourcecountry": "US",
                    },
                ]
            }

    def fake_get(*args, **kwargs):
        return FakeResponse()

    monkeypatch.setattr("src.disruption_monitor.requests.get", fake_get)
    result = fetch_disruption_articles("Logistics", "7d")
    assert len(result) == 1
    assert result.iloc[0]["attention"] == "High attention"
    assert result.iloc[0]["topic"] == "Logistics"
    assert result.iloc[0]["seendate"] == "2026-12-25 12:00"


def test_disruption_feed_rejects_invalid_topic_and_timespan():
    with pytest.raises(ValueError):
        fetch_disruption_articles("Not a topic", "7d")
    with pytest.raises(ValueError):
        fetch_disruption_articles("All signals", "30d")
