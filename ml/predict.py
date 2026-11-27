"""Load a trained PayGuard model and score transactions.

The same feature engineering code is used at training and inference time.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import joblib
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from ml.feature_engineering import FEATURE_COLUMNS, build_feature_frame, feature_matrix  # noqa: E402
from ml.train_model import DEFAULT_ARTIFACTS_DIR, DEFAULT_DATA_DIR, load_dataset  # noqa: E402

ARTIFACT_NAME = "isolation_forest.joblib"


class ModelNotAvailable(RuntimeError):
    """Raised when no trained artifact exists."""


def load_artifact(artifacts_dir: str | Path = DEFAULT_ARTIFACTS_DIR) -> dict:
    path = Path(artifacts_dir) / ARTIFACT_NAME
    if not path.exists():
        raise ModelNotAvailable(
            f"No trained model at {path}. Run 'python manage.py train_anomaly_model' first."
        )
    return joblib.load(path)


def score_transactions(
    transactions: pd.DataFrame,
    accounts: pd.DataFrame,
    artifact: dict,
) -> pd.DataFrame:
    """Return transaction_id, anomaly_score, is_anomalous, per-feature values.

    Only SUCCESS transactions are scored; each input feature value is returned so
    the UI can compare it with the training baseline.
    """
    frame = build_feature_frame(transactions, accounts)
    matrix = feature_matrix(frame)
    transformed = artifact["imputer"].transform(matrix)
    scores = -artifact["model"].score_samples(transformed)

    result = frame[["transaction_id", "account_id", "customer_id"] + FEATURE_COLUMNS].copy()
    result["anomaly_score"] = scores
    result["is_anomalous"] = result["anomaly_score"] > artifact["threshold"]
    result = result.sort_values("anomaly_score", ascending=False).reset_index(drop=True)
    return result


def explain_features(row: pd.Series, artifact: dict) -> list[dict[str, object]]:
    """Compare one transaction's feature values with the training baseline.

    This is a descriptive comparison, not a causal attribution.
    """
    baseline = artifact.get("feature_baseline", {})
    explanations = []
    for feature in FEATURE_COLUMNS:
        value = row.get(feature)
        stats = baseline.get(feature, {})
        p95 = stats.get("p95")
        p99 = stats.get("p99")
        ratio = None
        if p95 not in (None, 0) and pd.notna(value):
            ratio = float(value) / float(p95)
        if pd.isna(value):
            comparison = "missing value imputed with the training median"
        elif p99 is not None and value > p99:
            comparison = f"above the 99th percentile of the training baseline ({p99:,.2f})"
        elif p95 is not None and value > p95:
            comparison = f"above the 95th percentile of the training baseline ({p95:,.2f})"
        else:
            comparison = "within the normal range of the training baseline"
        explanations.append(
            {
                "feature": feature,
                "value": None if pd.isna(value) else round(float(value), 4),
                "baseline_median": stats.get("median"),
                "baseline_p95": p95,
                "baseline_p99": p99,
                "ratio_to_p95": None if ratio is None else round(ratio, 2),
                "comparison": comparison,
            }
        )
    return explanations


def main() -> int:
    parser = argparse.ArgumentParser(description="Score transactions with the trained PayGuard model.")
    parser.add_argument("--data-dir", default=str(DEFAULT_DATA_DIR))
    parser.add_argument("--artifacts-dir", default=str(DEFAULT_ARTIFACTS_DIR))
    parser.add_argument("--top", type=int, default=10)
    args = parser.parse_args()

    dataset = load_dataset(args.data_dir)
    artifact = load_artifact(args.artifacts_dir)
    scored = score_transactions(dataset["transactions"], dataset["accounts"], artifact)
    flagged = int(scored["is_anomalous"].sum())
    print(f"Scored {len(scored)} successful transactions; {flagged} above threshold.")
    print(scored.head(args.top)[["transaction_id", "customer_id", "anomaly_score", "is_anomalous"]])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
