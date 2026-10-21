"""Data Trust Score tests."""

from __future__ import annotations

from ai_advisor.trust_score import DIMENSIONS, calculate_trust_score


def test_scores_are_percentages(cleaned):
    scores = calculate_trust_score(cleaned["transactions"], cleaned["accounts"])

    for dimension in (*DIMENSIONS, "Overall"):
        assert 0.0 <= scores[dimension] <= 100.0


def test_overall_is_the_mean_of_dimensions(cleaned):
    scores = calculate_trust_score(cleaned["transactions"], cleaned["accounts"])
    expected = round(sum(scores[dimension] for dimension in DIMENSIONS) / len(DIMENSIONS), 2)

    assert abs(scores["Overall"] - expected) <= 0.02


def test_dirty_batch_scores_lower_than_cleaned_batch(cleaned, splits):
    processed, quarantine = splits

    dirty = calculate_trust_score(cleaned["transactions"], cleaned["accounts"])
    clean = calculate_trust_score(processed, cleaned["accounts"])
    batch = calculate_trust_score(quarantine.drop("Quarantine_Reason"), cleaned["accounts"])

    assert dirty["Overall"] < clean["Overall"]
    assert batch["Overall"] < clean["Overall"]


def test_perfect_dataset_scores_100(spark, cleaned):
    """A row with no rule violation at all must score 100% on every dimension."""
    valid_account = cleaned["accounts"].select("Account_Number").first()["Account_Number"]
    frame = spark.createDataFrame(
        [
            (
                "TX1",
                valid_account,
                100.0,
                "2025-07-25 06:11:54",
                "Deposit",
                "Success",
                "C0001",
                "Utilities",
                "D1",
                "Kochi",
            )
        ],
        schema=(
            "Transaction_ID string, Account_Number string, Amount double, Timestamp string, "
            "Transaction_Type string, Status string, Beneficiary_Account string, "
            "Merchant_Category string, Device_ID string, Location_City string"
        ),
    )
    scores = calculate_trust_score(frame, cleaned["accounts"])

    assert scores["Overall"] == 100.0
    for dimension in DIMENSIONS:
        assert scores[dimension] == 100.0


def test_empty_frame_scores_zero(spark, cleaned):
    empty = cleaned["transactions"].limit(0)
    scores = calculate_trust_score(empty, cleaned["accounts"])

    assert scores["Overall"] == 0.0
    assert scores["Total_Records"] == 0
