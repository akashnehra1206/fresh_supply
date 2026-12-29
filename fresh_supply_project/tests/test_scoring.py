import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pandas as pd
import pytest
from src.data_generator import generate_suppliers
from src.scoring import DEFAULT_WEIGHTS, calculate_scores, calculate_evidence_aware_scores, validate_weights

def test_dataset_has_120_suppliers_and_all_categories_regions():
    df = generate_suppliers(120, 42)
    assert len(df) == 120
    assert df["category"].nunique() == 6
    assert df["region"].nunique() == 6
    assert df["supplier_id"].is_unique

def test_default_dataset_has_120_suppliers_and_practical_procurement_fields():
    df = generate_suppliers()
    assert len(df) == 120
    assert df["supplier_id"].is_unique
    assert df["category"].nunique() == 6
    assert df["region"].nunique() == 6
    assert df["supplier_profile"].nunique() == 6
    assert df["category"].value_counts().to_dict() == {category: 20 for category in df["category"].unique()}
    assert df["region"].value_counts().to_dict() == {region: 20 for region in df["region"].unique()}
    assert df["product"].nunique() == 24
    assert (df["product"].value_counts() == 5).all()
    assert (df["supplier_profile"].value_counts() == 20).all()
    pair_counts = df.groupby(["region", "category"]).size()
    assert len(pair_counts) == 36
    assert pair_counts.min() >= 3
    assert pair_counts.max() <= 4
    required = {
        "estimated_unit_price_usd_per_kg", "minimum_order_tonnes",
        "monthly_capacity_tonnes", "lead_time_days", "cold_chain_score",
        "traceability_score", "payment_terms_days",
    }
    assert required.issubset(df.columns)
    assert df["estimated_unit_price_usd_per_kg"].gt(0).all()
    assert df["monthly_capacity_tonnes"].ge(df["minimum_order_tonnes"]).all()
    assert df["lead_time_days"].between(1, 45).all()


def test_synthetic_dataset_is_reproducible_and_has_realistic_tradeoffs():
    first = generate_suppliers(120, 42)
    second = generate_suppliers(120, 42)
    pd.testing.assert_frame_equal(first, second)
    assert first["quality_score"].std() > 8
    assert first["risk_score"].std() > 8
    assert first["estimated_unit_price_usd_per_kg"].std() > 0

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


def test_sourcing_shortlist_respects_buyer_gates():
    from src.decision_engine import recommend_suppliers

    df = calculate_scores(generate_suppliers(120, 42), DEFAULT_WEIGHTS)
    shortlist, summary = recommend_suppliers(
        df,
        category="Vegetables",
        risk_ceiling=100,
        min_quality=0,
        min_delivery=0,
        top_n=5,
    )
    assert len(shortlist) == 5
    assert summary["eligible_count"] == int((df["category"] == "Vegetables").sum())
    assert shortlist["composite_score"].is_monotonic_decreasing


def test_sourcing_shortlist_can_require_compliance_indicators():
    from src.decision_engine import recommend_suppliers

    df = calculate_scores(generate_suppliers(120, 42), DEFAULT_WEIGHTS)
    shortlist, _ = recommend_suppliers(
        df,
        category="Vegetables",
        risk_ceiling=100,
        require_food_safety=True,
        require_ethical_labour=True,
        top_n=20,
    )
    assert (shortlist["food_safety_verified"] == 1).all()
    assert (shortlist["ethical_labour_verified"] == 1).all()


def test_perishability_assessment_uses_explicit_planning_inputs():
    from src.decision_engine import assess_perishability

    df = calculate_scores(generate_suppliers(120, 42), DEFAULT_WEIGHTS)
    result = assess_perishability(df, "Vegetables", "Tomatoes", 500, 30, 1, 4)
    assert len(result) > 0
    assert (result["expected_arrival_days"] == 1 + result["avg_delay_days"]).all()
    assert (result["freshness_buffer_days"] == result["remaining_shelf_life_at_receipt_days"] - 4).all()
    assert set(result["freshness_status"]).issubset({"Viable", "Tight", "Infeasible"})


def test_risk_watchlist_flags_low_service_and_exposure():
    from src.decision_engine import build_risk_watchlist

    df = calculate_scores(generate_suppliers(120, 42), DEFAULT_WEIGHTS)
    watch = build_risk_watchlist(df, risk_threshold=0, min_on_time_pct=100, max_avg_delay_days=0)
    assert len(watch) == len(df)
    assert watch["review_flags"].str.len().gt(0).all()


def test_award_pack_never_authorises_an_award():
    from src.decision_engine import build_award_pack, recommend_suppliers

    df = calculate_scores(generate_suppliers(120, 42), DEFAULT_WEIGHTS)
    shortlist, summary = recommend_suppliers(df, "Vegetables", risk_ceiling=100, top_n=3)
    pack = build_award_pack(shortlist, summary)
    assert pack["award_authorised"] is False
    assert len(pack["recommended_supplier_ids"]) == 3
    assert pack["required_human_checks"]


def test_document_extraction_reads_plain_text_locally():
    from src.document_intelligence import build_document_context, extract_document_text
    import json

    text, metadata = extract_document_text("supplier_notes.txt", b"Supplier: Example Foods\\nCertificate expiry: 2027-01-01")
    payload = json.loads(build_document_context("supplier_notes.txt", text, metadata))
    assert "Example Foods" in payload["extracted_text"]
    assert "untrusted" in payload["handling"].lower()


def test_gemini_tool_supplier_search_is_read_only_and_bounded():
    from src.ai_advisor import execute_advisor_tool

    df = calculate_scores(generate_suppliers(120, 42), DEFAULT_WEIGHTS)
    result = execute_advisor_tool(
        "search_suppliers",
        {"category": "Vegetables", "product": "Tomatoes", "top_n": 3},
        df,
    )
    assert result["eligible_count"] >= len(result["suppliers"])
    assert len(result["suppliers"]) <= 3
    assert all(row["product"] == "Tomatoes" for row in result["suppliers"])
    assert "Synthetic" in result["data_notice"]


def test_gemini_tool_comparison_rejects_unknown_supplier_ids():
    from src.ai_advisor import execute_advisor_tool

    df = calculate_scores(generate_suppliers(120, 42), DEFAULT_WEIGHTS)
    result = execute_advisor_tool(
        "compare_suppliers",
        {"supplier_ids": ["SUP-001", "SUP-999"]},
        df,
    )
    assert "error" in result
    assert "SUP-999" in result["error"]


def test_gemini_tool_runner_only_allows_declared_tools():
    from src.ai_advisor import execute_advisor_tool

    df = calculate_scores(generate_suppliers(24, 42), DEFAULT_WEIGHTS)
    result = execute_advisor_tool("delete_supplier", {"supplier_id": "SUP-001"}, df)
    assert result == {"error": "Tool is not allowlisted."}


def test_gemini_tool_can_run_perishability_sensitivity():
    from src.ai_advisor import execute_advisor_tool

    df = calculate_scores(generate_suppliers(120, 42), DEFAULT_WEIGHTS)
    result = execute_advisor_tool(
        "assess_perishability",
        {
            "category": "Vegetables",
            "product": "Tomatoes",
            "daily_demand_units": 250,
            "shelf_life_days_at_dispatch": 12,
            "transit_days": 2,
            "target_cover_days": 4,
            "top_n": 5,
        },
        df,
    )
    assert result["supplier_assessments"]
    assert result["assumptions"]["daily_demand_units"] == 250
    assert "not a demand forecast" in result["method"]


def test_commercial_sourcing_gates_respect_volume_price_and_cold_chain():
    from src.decision_engine import recommend_suppliers

    df = calculate_scores(generate_suppliers(120, 42), DEFAULT_WEIGHTS)
    vegetable_rows = df[df["category"] == "Vegetables"]
    first_product = str(vegetable_rows.iloc[0]["product"])
    candidate = vegetable_rows[vegetable_rows["product"] == first_product].iloc[0]
    shortlist, summary = recommend_suppliers(
        df,
        category="Vegetables",
        product=str(candidate["product"]),
        risk_ceiling=100,
        min_quality=0,
        min_delivery=0,
        required_monthly_volume_tonnes=float(candidate["monthly_capacity_tonnes"]),
        max_unit_price_usd_per_kg=float(candidate["estimated_unit_price_usd_per_kg"]),
        min_cold_chain_score=float(candidate["cold_chain_score"]),
        top_n=20,
    )
    assert candidate["supplier_id"] in set(shortlist["supplier_id"])
    assert summary["criteria"]["required_monthly_volume_tonnes"] == float(candidate["monthly_capacity_tonnes"])
    assert (shortlist["monthly_capacity_tonnes"] >= candidate["monthly_capacity_tonnes"]).all()
    assert (shortlist["minimum_order_tonnes"] <= candidate["monthly_capacity_tonnes"]).all()
    assert (shortlist["estimated_unit_price_usd_per_kg"] <= candidate["estimated_unit_price_usd_per_kg"]).all()
    assert (shortlist["cold_chain_score"] >= candidate["cold_chain_score"]).all()


def test_commercial_gates_can_exclude_all_infeasible_suppliers():
    from src.decision_engine import recommend_suppliers

    df = calculate_scores(generate_suppliers(120, 42), DEFAULT_WEIGHTS)
    shortlist, summary = recommend_suppliers(
        df,
        category="Vegetables",
        required_monthly_volume_tonnes=1_000_000,
        risk_ceiling=100,
        min_quality=0,
        min_delivery=0,
    )
    assert shortlist.empty
    assert summary["eligible_count"] == 0



def test_ai_context_includes_commercial_and_operating_supplier_evidence():
    import json
    from src.ai_advisor import build_supplier_context

    df = calculate_scores(generate_suppliers(120, 42), DEFAULT_WEIGHTS)
    context = json.loads(
        build_supplier_context(df, DEFAULT_WEIGHTS, "Balanced", "Compare tomato suppliers for a retail buyer.")
    )
    fields = {
        "estimated_unit_price_usd_per_kg",
        "minimum_order_tonnes",
        "monthly_capacity_tonnes",
        "lead_time_days",
        "cold_chain_score",
        "traceability_score",
    }
    assert context["supplier_evidence"]
    assert fields.issubset(context["supplier_evidence"][0].keys())


def test_ai_supplier_search_can_apply_commercial_eligibility_gates():
    from src.ai_advisor import execute_advisor_tool

    df = calculate_scores(generate_suppliers(120, 42), DEFAULT_WEIGHTS)
    vegetable_rows = df[df["category"] == "Vegetables"]
    first_product = str(vegetable_rows.iloc[0]["product"])
    candidate = vegetable_rows[vegetable_rows["product"] == first_product].iloc[0]
    result = execute_advisor_tool(
        "search_suppliers",
        {
            "category": "Vegetables",
            "product": str(candidate["product"]),
            "required_monthly_volume_tonnes": float(candidate["monthly_capacity_tonnes"]),
            "maximum_unit_price_usd_per_kg": float(candidate["estimated_unit_price_usd_per_kg"]),
            "minimum_cold_chain_score": float(candidate["cold_chain_score"]),
            "top_n": 10,
        },
        df,
    )
    assert "error" not in result
    assert any(row["supplier_id"] == candidate["supplier_id"] for row in result["suppliers"])
    assert result["criteria"]["required_monthly_volume_tonnes"] == float(candidate["monthly_capacity_tonnes"])
    assert "estimated_unit_price_usd_per_kg" in result["suppliers"][0]



def test_evidence_aware_score_renormalises_only_observed_dimensions():
    frame = pd.DataFrame([
        {
            "supplier_id": "S-1",
            "quality_score": 90,
            "delivery_score": 80,
            "financial_stability": pd.NA,
            "price_competitiveness": pd.NA,
            "sustainability_score": pd.NA,
            "certification_score": pd.NA,
        }
    ])
    result = calculate_evidence_aware_scores(frame).iloc[0]

    assert result["score_coverage_pct"] == 50
    assert result["score_dimension_count"] == 2
    assert result["composite_score"] == 85
    assert result["rank"] == 1
    assert result["score_status"] == "Provisional · partial evidence"


def test_evidence_aware_score_does_not_rank_below_minimum_evidence_coverage():
    frame = pd.DataFrame([
        {
            "supplier_id": "S-1",
            "quality_score": 95,
            "delivery_score": pd.NA,
            "financial_stability": pd.NA,
            "price_competitiveness": pd.NA,
            "sustainability_score": pd.NA,
            "certification_score": pd.NA,
        }
    ])
    result = calculate_evidence_aware_scores(frame, minimum_evidence_weight=50).iloc[0]

    assert result["score_coverage_pct"] == 25
    assert pd.isna(result["composite_score"])
    assert pd.isna(result["rank"])
    assert result["score_status"] == "Insufficient evidence"


def test_evidence_aware_score_preserves_full_scorecard_when_all_dimensions_exist():
    frame = pd.DataFrame([{
        "supplier_id": "S-1",
        "quality_score": 90,
        "delivery_score": 80,
        "financial_stability": 70,
        "price_competitiveness": 60,
        "sustainability_score": 50,
        "certification_score": 40,
    }])
    result = calculate_evidence_aware_scores(frame).iloc[0]

    expected = sum(frame.iloc[0][key] * weight / 100 for key, weight in DEFAULT_WEIGHTS.items())
    assert result["score_coverage_pct"] == 100
    assert result["score_dimension_count"] == 6
    assert result["composite_score"] == round(expected, 2)
    assert result["score_status"] == "Full scorecard coverage"


def test_evidence_aware_score_validates_dimension_range_and_threshold():
    frame = pd.DataFrame([{
        "supplier_id": "S-1",
        "quality_score": 101,
        "delivery_score": 80,
        "financial_stability": 70,
        "price_competitiveness": 60,
        "sustainability_score": 50,
        "certification_score": 40,
    }])
    with pytest.raises(ValueError, match="between 0 and 100"):
        calculate_evidence_aware_scores(frame)
    with pytest.raises(ValueError, match="minimum_evidence_weight"):
        calculate_evidence_aware_scores(frame.assign(quality_score=90), minimum_evidence_weight=0)
