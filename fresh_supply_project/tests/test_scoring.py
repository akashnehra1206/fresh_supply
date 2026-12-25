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
