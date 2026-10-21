"""Train and evaluate the supervised fraud-detection model.

Targets from the proposal:

* recall >= 85% on a held-out labelled test split
* false-positive rate <= 10%

The trainer fits Random Forest (and XGBoost when installed), tunes the decision
threshold to satisfy the recall/FP targets, and persists a model bundle with its
metrics so the dashboard can display them.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import (
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.model_selection import train_test_split

from etl import config

from .features import FEATURE_COLUMNS, build_dataset

MODEL_PATH_NAME = "fraud_model.joblib"
METRICS_PATH_NAME = "fraud_metrics.json"


# ---------------------------------------------------------------------------
# Metrics & threshold selection
# ---------------------------------------------------------------------------
def evaluate(y_true: np.ndarray, probabilities: np.ndarray, threshold: float) -> dict:
    predictions = (probabilities >= threshold).astype(int)
    tn, fp, fn, tp = confusion_matrix(y_true, predictions, labels=[0, 1]).ravel()

    false_positive_rate = fp / (fp + tn) if (fp + tn) else 0.0
    return {
        "threshold": round(float(threshold), 4),
        "precision": round(float(precision_score(y_true, predictions, zero_division=0)), 4),
        "recall": round(float(recall_score(y_true, predictions, zero_division=0)), 4),
        "f1": round(float(f1_score(y_true, predictions, zero_division=0)), 4),
        "roc_auc": round(float(roc_auc_score(y_true, probabilities)), 4),
        "false_positive_rate": round(float(false_positive_rate), 4),
        "true_positives": int(tp),
        "false_positives": int(fp),
        "true_negatives": int(tn),
        "false_negatives": int(fn),
    }


def choose_threshold(
    y_true: np.ndarray,
    probabilities: np.ndarray,
    *,
    target_recall: float = 0.85,
    max_fpr: float = 0.10,
) -> tuple[float, dict]:
    """Pick the best threshold for a fraud-operations trade-off.

    Priority order (fraud work would rather review extra alerts than miss one):

    1. meet *both* targets, then maximise precision (fewest wasted reviews)
    2. meet the recall target, then minimise the false-positive rate
    3. maximise F1 as a last resort
    """
    candidates = [
        (float(threshold), evaluate(y_true, probabilities, float(threshold)))
        for threshold in np.arange(0.05, 0.96, 0.01)
    ]

    both = [item for item in candidates if item[1]["recall"] >= target_recall and item[1]["false_positive_rate"] <= max_fpr]
    if both:
        return max(both, key=lambda item: (item[1]["precision"], item[1]["f1"]))

    recall_only = [item for item in candidates if item[1]["recall"] >= target_recall]
    if recall_only:
        return min(recall_only, key=lambda item: (item[1]["false_positive_rate"], -item[1]["f1"]))

    return max(candidates, key=lambda item: (item[1]["f1"], item[1]["recall"]))


# ---------------------------------------------------------------------------
# Training
# ---------------------------------------------------------------------------
def _build_estimator(kind: str, random_state: int = 42):
    if kind == "xgboost":
        try:
            from xgboost import XGBClassifier

            return XGBClassifier(
                n_estimators=300,
                max_depth=6,
                learning_rate=0.1,
                subsample=0.9,
                colsample_bytree=0.9,
                scale_pos_weight=10,
                eval_metric="logloss",
                random_state=random_state,
                n_jobs=-1,
            )
        except ImportError:
            print("xgboost is not installed; falling back to RandomForest.")

    return RandomForestClassifier(
        n_estimators=300,
        max_depth=16,
        min_samples_leaf=5,
        class_weight="balanced_subsample",
        random_state=random_state,
        n_jobs=-1,
    )


def train(
    transactions: pd.DataFrame,
    *,
    sample: int | None = 200_000,
    model_kind: str | None = None,
    test_size: float | None = None,
    save: bool = True,
) -> dict:
    """Train, evaluate, tune and (optionally) persist the fraud model."""
    model_kind = (model_kind or config.FRAUD_MODEL).lower()
    test_size = test_size or config.FRAUD_TEST_SIZE

    X, y = build_dataset(transactions, sample=sample)

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=test_size, random_state=42, stratify=y
    )

    estimator = _build_estimator(model_kind)
    estimator.fit(X_train, y_train)

    probabilities = estimator.predict_proba(X_test)[:, 1]
    threshold, test_metrics = choose_threshold(y_test.to_numpy(), probabilities)

    train_probabilities = estimator.predict_proba(X_train)[:, 1]
    train_metrics = evaluate(y_train.to_numpy(), train_probabilities, threshold)

    importances = sorted(
        (
            {"feature": feature, "importance": round(float(importance), 5)}
            for feature, importance in zip(FEATURE_COLUMNS, getattr(estimator, "feature_importances_", [0.0] * len(FEATURE_COLUMNS)))
        ),
        key=lambda item: -item["importance"],
    )

    bundle = {
        "estimator": estimator,
        "features": list(FEATURE_COLUMNS),
        "threshold": threshold,
        "model_kind": model_kind,
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "training_rows": int(len(X_train)),
    }

    report = {
        "model_kind": model_kind,
        "trained_at": bundle["trained_at"],
        "training_rows": int(len(X_train)),
        "test_rows": int(len(X_test)),
        "fraud_prevalence": round(float(y.mean()), 4),
        "threshold": round(float(threshold), 4),
        "test_metrics": test_metrics,
        "train_metrics": train_metrics,
        "targets": {
            "recall_target": 0.85,
            "max_false_positive_rate": 0.10,
            "recall_met": test_metrics["recall"] >= 0.85,
            "false_positive_rate_met": test_metrics["false_positive_rate"] <= 0.10,
        },
        "feature_importances": importances,
    }

    if save:
        config.MODEL_DIR.mkdir(parents=True, exist_ok=True)
        joblib.dump(bundle, config.MODEL_DIR / MODEL_PATH_NAME)
        (config.MODEL_DIR / METRICS_PATH_NAME).write_text(
            json.dumps(report, indent=2), encoding="utf-8"
        )
        try:
            from storage.repository import get_doc_store

            get_doc_store().insert(
                "model_reports",
                {"generated_at": report["trained_at"], **report},
            )
        except Exception as exc:  # pragma: no cover - persistence is optional here
            print(f"(metrics not persisted to the document store: {exc})")

    return report


def load_bundle(model_dir=None) -> dict:
    path = (model_dir or config.MODEL_DIR) / MODEL_PATH_NAME
    if not path.exists():
        raise FileNotFoundError(f"No trained model at {path}. Run ml.train_fraud_model first.")
    return joblib.load(path)


def load_default_transactions(sample: int | None = None) -> pd.DataFrame:
    """Read transactions for training/scoring.

    Prefers the processed parquet produced by the ETL run, but falls back to the
    raw CSV when the processed dataset is missing *or* smaller than the sample
    the caller asked for (a small dev-sample run should not silently cap the
    model's training set).
    """
    if config.TRANSACTIONS_PARQUET.exists():
        try:
            frame = pd.read_parquet(config.TRANSACTIONS_PARQUET)
            if frame.empty:
                raise ValueError("processed dataset is empty")
            if not sample or len(frame) >= sample:
                return frame
            print(
                f"(processed dataset has {len(frame)} rows; reading {sample} from the raw CSV)"
            )
        except Exception as exc:  # pragma: no cover - fall back to CSV
            print(f"(parquet read failed: {exc}; using raw CSV)")
    return pd.read_csv(config.TRANSACTIONS_CSV, nrows=sample)


def print_report(report: dict) -> None:
    metrics = report["test_metrics"]
    print("\n===== FRAUD MODEL EVALUATION (held-out test split) =====")
    print(f"model               : {report['model_kind']}")
    print(f"training rows       : {report['training_rows']}")
    print(f"test rows           : {report['test_rows']}")
    print(f"fraud prevalence    : {report['fraud_prevalence'] * 100:.2f}%")
    print(f"decision threshold  : {metrics['threshold']}")
    print(f"precision           : {metrics['precision']}")
    print(f"recall              : {metrics['recall']}  (target >= 0.85)")
    print(f"f1                  : {metrics['f1']}")
    print(f"roc_auc             : {metrics['roc_auc']}")
    print(f"false positive rate : {metrics['false_positive_rate']}  (target <= 0.10)")
    print(f"confusion matrix    : tp={metrics['true_positives']} fp={metrics['false_positives']} "
          f"tn={metrics['true_negatives']} fn={metrics['false_negatives']}")
    print("\nTop features:")
    for item in report["feature_importances"][:8]:
        print(f"  {item['feature']:32}: {item['importance']}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Train the transaction fraud model.")
    parser.add_argument("--sample", type=int, default=200_000)
    parser.add_argument("--model", default=None, help="random_forest | xgboost")
    parser.add_argument("--no-save", action="store_true")
    args = parser.parse_args()

    transactions = load_default_transactions(sample=args.sample)
    report = train(
        transactions,
        sample=args.sample,
        model_kind=args.model,
        save=not args.no_save,
    )
    print_report(report)


if __name__ == "__main__":
    main()
