import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pandas as pd
import pytest
from src.data_generator import generate_suppliers
from src.scoring import DEFAULT_WEIGHTS, calculate_scores, validate_weights

def test_dataset_has_120_suppliers_and_all_categories_regions():
    df = generate_suppliers(120, 42)
    assert len(df) == 120
    assert df["category"].nunique() == 6
    assert df["region"].nunique() == 6
    assert df["supplier_id"].is_unique

def test_scores_are_between_zero_and_100():
    df = generate_suppliers()
    ranked = calculate_scores(df, DEFAULT_WEIGHTS)
    assert ranked["composite_score"].between(0,100).all()
    assert ranked["rank"].min() == 1

def test_weights_must_total_100():
    bad = DEFAULT_WEIGHTS.copy()
    bad["quality_score"] = 20
    with pytest.raises(ValueError):
        validate_weights(bad)


def test_ai_context_contains_synthetic_data_notice_and_current_weights():
    import json
    from src.ai_advisor import build_supplier_context

    df = calculate_scores(generate_suppliers(24, 42), DEFAULT_WEIGHTS)
    context = json.loads(build_supplier_context(df, DEFAULT_WEIGHTS, "Balanced", "Which are the best suppliers?"))
    assert "synthetic" in context["data_notice"].lower()
    assert context["weights_percent"] == DEFAULT_WEIGHTS
    assert context["supplier_count_in_scope"] == 24
    assert context["supplier_evidence"]


def test_ai_context_filters_requested_category():
    import json
    from src.ai_advisor import build_supplier_context

    df = calculate_scores(generate_suppliers(36, 42), DEFAULT_WEIGHTS)
    context = json.loads(build_supplier_context(df, DEFAULT_WEIGHTS, "Balanced", "Recommend suppliers for vegetables"))
    assert context["scope"] == "category: Vegetables"
    assert context["supplier_count_in_scope"] == int((df["category"] == "Vegetables").sum())
    assert len(context["supplier_evidence"]) == context["supplier_count_in_scope"]
    assert all(row["category"] == "Vegetables" for row in context["supplier_evidence"])

def test_ai_context_matches_singular_product_names():
    import json
    from src.ai_advisor import build_supplier_context

    df = calculate_scores(generate_suppliers(120, 42), DEFAULT_WEIGHTS)
    context = json.loads(build_supplier_context(df, DEFAULT_WEIGHTS, "Balanced", "Find tomato suppliers"))
    assert context["scope"] == "product: Tomatoes"
    assert context["supplier_count_in_scope"] == int((df["product"] == "Tomatoes").sum())
    assert len(context["supplier_evidence"]) == context["supplier_count_in_scope"]
    assert all(row["product"] == "Tomatoes" for row in context["supplier_evidence"])
