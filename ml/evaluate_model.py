"""Re-evaluate the saved PayGuard model without retraining.

Running this script must reproduce the metrics stored in the model metadata; any
mismatch is reported.  It rewrites reports/model_evaluation.json and .txt.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from ml.feature_engineering import build_feature_frame, feature_matrix  # noqa: E402
from ml.predict import load_artifact  # noqa: E402
from ml.train_model import (  # noqa: E402
    DEFAULT_ARTIFACTS_DIR,
    DEFAULT_DATA_DIR,
    DEFAULT_REPORTS_DIR,
    FPR_TARGET,
    LIMITATIONS,
    TRAIN_FRACTION,
    VALIDATION_FRACTION,
    add_labels,
    add_partitions,
    build_label_index,
    compute_metrics,
    dataset_fingerprint,
    load_dataset,
    rule_comparison,
    scenario_detection,
    write_evaluation_reports,
)


def run_evaluation(
    *,
    data_dir: str | Path = DEFAULT_DATA_DIR,
    artifacts_dir: str | Path = DEFAULT_ARTIFACTS_DIR,
    reports_dir: str | Path = DEFAULT_REPORTS_DIR,
    write: bool = True,
) -> dict[str, object]:
    dataset = load_dataset(data_dir)
    artifact = load_artifact(artifacts_dir)
    metadata_path = Path(artifacts_dir) / "model_metadata.json"
    metadata = json.loads(metadata_path.read_text(encoding="utf-8")) if metadata_path.exists() else {}

    features = build_feature_frame(dataset["transactions"], dataset["accounts"])
    features = add_partitions(features, dataset["labels"])
    features = add_labels(features, build_label_index(dataset["labels"]))

    validation = features[features["partition"] == "validation"]
    test = features[features["partition"] == "test"]

    def scores(frame: pd.DataFrame) -> pd.Series:
        raw = artifact["model"].score_samples(artifact["imputer"].transform(feature_matrix(frame)))
        return pd.Series(-raw, index=frame.index)

    validation_scores = scores(validation)
    test_scores = scores(test)
    threshold = float(artifact["threshold"])

    validation_predictions = validation_scores > threshold
    test_predictions = test_scores > threshold

    test_metrics = compute_metrics(test["is_injected_risk"], test_predictions, test_scores)
    validation_metrics = compute_metrics(
        validation["is_injected_risk"], validation_predictions, validation_scores
    )
    detection = scenario_detection(test, test_predictions)
    ml_only_types = [
        "LARGE_AMOUNT",
        "ODD_HOURS_ACTIVITY",
        "ROUND_AMOUNT_TRANSFER",
        "DORMANT_ACCOUNT_REACTIVATION",
        "HIGH_VELOCITY_BELOW_RULE",
        "NEW_DEVICE_ACTIVITY",
    ]
    ml_only = {name: detection[name] for name in ml_only_types if name in detection}
    extra_txns = int(sum(v["transactions"] for v in ml_only.values()))
    extra_flags = int(sum(v["transactions_flagged"] for v in ml_only.values()))
    rules = rule_comparison(test, dataset["customers"], test_predictions)

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "model_version": artifact.get("model_version"),
        "model": "sklearn.ensemble.IsolationForest",
        "artifact": "ml/artifacts/isolation_forest.joblib",
        "metadata": "ml/artifacts/model_metadata.json",
        "dataset": {
            "directory": str(data_dir),
            "fingerprint_sha256": dataset_fingerprint(data_dir),
            "transactions": int(len(features)),
            "scored_successful_transactions": int(len(features)),
            "baseline_training_transactions": int(
                ((features["partition"] == "train") & ~features["is_injected_risk"]).sum()
            ),
            "labelled_scenario_transactions": int(features["is_injected_risk"].sum()),
        },
        "split": {
            "method": "chronological 70/15/15 by timestamp; scenario episodes kept intact",
            "train_rows": int((features["partition"] == "train").sum()),
            "train_baseline_rows": int(
                ((features["partition"] == "train") & ~features["is_injected_risk"]).sum()
            ),
            "validation_rows": int(len(validation)),
            "test_rows": int(len(test)),
            "cut_points": {
                "train_end": str(features["transaction_timestamp"].quantile(TRAIN_FRACTION)),
                "validation_end": str(features["transaction_timestamp"].quantile(VALIDATION_FRACTION)),
            },
        },
        "config": {
            **metadata.get("model_parameters", {}),
            "features": artifact["feature_columns"],
        },
        "threshold": {
            "value": round(threshold, 8),
            "method": metadata.get(
                "threshold_method",
                "99th percentile of validation NORMAL anomaly scores",
            ),
            "target_validation_false_positive_rate": FPR_TARGET,
            "score_definition": "anomaly_score = -score_samples(); higher means more unusual",
            "is_probability": False,
        },
        "metrics": {"validation": validation_metrics, "test": test_metrics},
        "scenario_detection_test": detection,
        "additional_ml_only_scenarios": {
            "description": "Injected unusual scenarios not aligned with rules R1-R4.",
            "types": ml_only,
            "transactions": extra_txns,
            "transactions_flagged": extra_flags,
            "detection_rate": round(extra_flags / extra_txns, 4) if extra_txns else 0.0,
        },
        "rule_comparison_test": rules,
        "feature_baseline": artifact.get("feature_baseline", {}),
        "sklearn_version": artifact.get("sklearn_version"),
        "limitations": LIMITATIONS,
        "reproducibility_check": {
            "stored_test_metrics": metadata.get("evaluation_metrics", {}).get("test"),
            "recomputed_test_metrics": test_metrics,
            "matches": metadata.get("evaluation_metrics", {}).get("test") == test_metrics,
        },
    }

    if write:
        write_evaluation_reports(report, reports_dir)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate the saved PayGuard model.")
    parser.add_argument("--data-dir", default=str(DEFAULT_DATA_DIR))
    parser.add_argument("--artifacts-dir", default=str(DEFAULT_ARTIFACTS_DIR))
    parser.add_argument("--reports-dir", default=str(DEFAULT_REPORTS_DIR))
    args = parser.parse_args()

    report = run_evaluation(
        data_dir=args.data_dir,
        artifacts_dir=args.artifacts_dir,
        reports_dir=args.reports_dir,
    )
    metrics = report["metrics"]["test"]
    print(f"Reproduced evaluation for {report['model_version']}")
    print(
        f"Test precision={metrics['precision']:.4f} recall={metrics['recall']:.4f} "
        f"f1={metrics['f1_score']:.4f} fpr={metrics['false_positive_rate']:.4f} "
        f"AP={metrics.get('average_precision_pr_auc')}"
    )
    check = report["reproducibility_check"]
    print("Reproducibility check:", "matches stored metadata" if check["matches"] else "MISMATCH")
    print(f"Reports written to {args.reports_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
