"""Score transactions with the trained fraud model.

The scorer is deliberately explainable: alongside the probability it records the
concrete signals that drove the decision (night-time, amount deviation, velocity,
geo jump, shared device), so the dashboard can show *why* an alert fired.
"""

from __future__ import annotations

import argparse

import numpy as np
import pandas as pd

from etl import config

from .features import FEATURE_COLUMNS, build_features
from .train_fraud_model import load_bundle, load_default_transactions


def risk_band(probability: float) -> str:
    if probability >= 0.90:
        return "critical"
    if probability >= 0.70:
        return "high"
    if probability >= 0.50:
        return "medium"
    if probability >= 0.25:
        return "low"
    return "info"


def explain(row: pd.Series) -> list[str]:
    """Human-readable drivers behind a scored transaction."""
    reasons: list[str] = []
    if row.get("is_night"):
        reasons.append("unusual night-time transaction")
    if row.get("amount_ratio_to_account_mean", 1.0) > 4:
        reasons.append(f"amount {row['amount_ratio_to_account_mean']:.1f}x the account average")
    if row.get("amount_zscore", 0.0) > 3:
        reasons.append("amount far outside the account's normal range")
    if row.get("txns_last_hour", 0) >= 3:
        reasons.append(f"{int(row['txns_last_hour'])} transactions in the last hour")
    elif row.get("txns_last_24h", 0) >= 8:
        reasons.append(f"{int(row['txns_last_24h'])} transactions in the last 24 hours")
    if row.get("geo_jump_speed_kmph", 0) > 500:
        reasons.append(f"implausible travel speed ({row['geo_jump_speed_kmph']:.0f} km/h)")
    elif row.get("is_new_city"):
        reasons.append("new city for this account")
    if row.get("device_shared"):
        reasons.append("device shared across multiple accounts")
    if row.get("is_high_risk_merchant"):
        reasons.append(f"high-risk merchant category ({row.get('Merchant_Category')})")
    if row.get("is_failed"):
        reasons.append(f"unusual status ({row.get('Status')})")
    return reasons


def score_transactions(
    transactions: pd.DataFrame,
    *,
    bundle: dict | None = None,
    threshold: float | None = None,
    sample: int | None = None,
) -> pd.DataFrame:
    """Return the transaction rows enriched with fraud scores and explanations."""
    bundle = bundle or load_bundle()
    features = bundle["features"]
    cutoff = bundle["threshold"] if threshold is None else threshold

    frame = build_features(transactions, sample=sample)
    probabilities = bundle["estimator"].predict_proba(frame[features])[:, 1]

    scored = frame.copy()
    scored["fraud_probability"] = np.round(probabilities, 6)
    scored["fraud_flag"] = (probabilities >= cutoff).astype(int)
    scored["risk_band"] = [risk_band(p) for p in probabilities]
    scored["reasons"] = [explain(row) for _, row in scored.iterrows()]
    return scored


def score_and_store(
    transactions: pd.DataFrame | None = None,
    *,
    sample: int | None = 50_000,
    max_alerts: int = 200,
) -> dict:
    """Score transactions and persist both the scores and the resulting alerts."""
    from storage.repository import save_fraud_alerts, store_transactions

    if transactions is None:
        transactions = load_default_transactions(sample=sample)

    scored = score_transactions(transactions, sample=sample)
    stored = store_transactions(scored.to_dict("records"))

    alerts = scored[scored["fraud_flag"] == 1].sort_values("fraud_probability", ascending=False)
    alerts = alerts.head(max_alerts)
    saved_alerts = save_fraud_alerts(alerts.to_dict("records"))

    summary = {
        "scored_records": int(len(scored)),
        "stored_transactions": int(stored),
        "alerts_saved": int(saved_alerts),
        "flagged_records": int(scored["fraud_flag"].sum()),
        "mean_probability": round(float(scored["fraud_probability"].mean()), 4),
        "bands": scored["risk_band"].value_counts().to_dict(),
    }
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Score transactions for fraud.")
    parser.add_argument("--sample", type=int, default=50_000)
    parser.add_argument("--store", action="store_true", help="Persist scores and alerts.")
    parser.add_argument("--top", type=int, default=10, help="Show the N riskiest transactions.")
    args = parser.parse_args()

    transactions = load_default_transactions(sample=args.sample)

    if args.store:
        summary = score_and_store(transactions, sample=args.sample)
        print("\n===== SCORING SUMMARY =====")
        for key, value in summary.items():
            print(f"{key:22}: {value}")
        return

    scored = score_transactions(transactions, sample=args.sample)
    columns = ["Transaction_ID", "Account_Number", "Amount", "Hour", "fraud_probability", "risk_band"]
    scored["Hour"] = pd.to_datetime(scored["Timestamp"]).dt.hour

    print("\n===== TOP FRAUD RISK TRANSACTIONS =====")
    print(scored.nlargest(args.top, "fraud_probability")[columns].to_string(index=False))

    print("\n===== RISK BAND DISTRIBUTION =====")
    print(scored["risk_band"].value_counts().to_string())
    print(f"\nFlagged for review: {int(scored['fraud_flag'].sum())} / {len(scored)}")


if __name__ == "__main__":
    main()
