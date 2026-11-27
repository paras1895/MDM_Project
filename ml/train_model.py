"""Train the PayGuard Isolation Forest anomaly detector.

Usage (from the ``payguard`` directory, with the virtualenv active):

    python ml/train_model.py
    python manage.py train_anomaly_model

Methodology (see MODEL_METHODOLOGY.md):

* Only SUCCESS transactions are scored.
* Features come exclusively from ml.feature_engineering (amount, rolling 1h count,
  account risk score, seconds since previous transaction).
* Chronological 70 / 15 / 15 split; scenario groups stay in one partition.
* The forest is fitted on *baseline normal* training rows only (scenario labels are
  never part of the feature matrix).
* The alert threshold is the 99th percentile of validation NORMAL anomaly scores,
  i.e. a documented 1% validation false-positive target. The test split is never
  used to choose the threshold or tune parameters.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import IsolationForest
from sklearn.impute import SimpleImputer
from sklearn.metrics import (
    average_precision_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from ml.feature_engineering import (  # noqa: E402
    FEATURE_COLUMNS,
    FEATURE_DESCRIPTIONS,
    build_feature_frame,
    feature_baseline,
    feature_matrix,
)

DEFAULT_DATA_DIR = PROJECT_ROOT / "data" / "synthetic"
DEFAULT_ARTIFACTS_DIR = PROJECT_ROOT / "ml" / "artifacts"
DEFAULT_REPORTS_DIR = PROJECT_ROOT / "reports"

TRAIN_FRACTION = 0.70
VALIDATION_FRACTION = 0.85
FPR_TARGET = 0.01
RANDOM_STATE = 42

LIMITATIONS = [
    "Isolation Forest is an unsupervised model: the anomaly score is not a probability of fraud.",
    "The model is trained on synthetic, deliberately simplified transaction behaviour.",
    "The 1% threshold targets a validation false-positive rate; real alert volumes depend on data quality.",
    "Rule R1 (KYC status) is not representable in the four numerical features, so the model cannot replace it.",
    "Feature-level explanations compare values with the training baseline; they are not causal explanations.",
    "Rapid fund movement (R3) is a relational pattern that a per-transaction model cannot fully capture.",
]

ID_COLUMNS = [
    "transaction_id",
    "account_id",
    "customer_id",
    "sender_account",
    "receiver_account",
    "device_id",
]


# ---------------------------------------------------------------------------
# Data loading and partitioning
# ---------------------------------------------------------------------------
def load_dataset(data_dir: str | Path = DEFAULT_DATA_DIR) -> dict[str, pd.DataFrame]:
    data_dir = Path(data_dir)
    read = lambda name: pd.read_csv(data_dir / name)  # noqa: E731
    transactions = read("transactions.csv")
    for column in ID_COLUMNS:
        if column in transactions.columns:
            transactions[column] = transactions[column].astype(str)
    return {
        "customers": read("customers.csv"),
        "accounts": read("accounts.csv"),
        "transactions": transactions,
        "labels": read("scenario_labels.csv"),
    }


def dataset_fingerprint(data_dir: str | Path = DEFAULT_DATA_DIR) -> str:
    path = Path(data_dir) / "transactions.csv"
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_label_index(labels: pd.DataFrame) -> dict[str, dict[str, object]]:
    """transaction_id -> {scenario_id, scenario_type, rule_hint}."""
    index: dict[str, dict[str, object]] = {}
    for row in labels.itertuples(index=False):
        ids = str(getattr(row, "transaction_ids", "") or "")
        for txn_id in [t for t in ids.split(";") if t]:
            index[txn_id] = {
                "scenario_id": getattr(row, "scenario_id"),
                "scenario_type": getattr(row, "scenario_type"),
                "rule_hint": getattr(row, "rule_hint"),
            }
    return index


def add_partitions(
    frame: pd.DataFrame, labels: pd.DataFrame
) -> pd.DataFrame:
    """Assign chronological partitions while keeping scenario groups together."""
    frame = frame.copy()
    timestamps = frame["transaction_timestamp"]
    t1 = timestamps.quantile(TRAIN_FRACTION)
    t2 = timestamps.quantile(VALIDATION_FRACTION)

    def bucket(ts: pd.Timestamp) -> str:
        if ts <= t1:
            return "train"
        if ts <= t2:
            return "validation"
        return "test"

    frame["partition"] = timestamps.map(bucket)

    # Force every transaction of a scenario into the partition of its start time so
    # that complete episodes are never split across train/validation/test.
    overrides: dict[str, str] = {}
    for row in labels.itertuples(index=False):
        start = pd.to_datetime(getattr(row, "start_time"), utc=True)
        scenario_partition = bucket(start)
        for txn_id in str(getattr(row, "transaction_ids", "")).split(";"):
            if txn_id:
                overrides[txn_id] = scenario_partition
    if overrides:
        frame["partition"] = [
            overrides.get(txn_id, partition)
            for txn_id, partition in zip(frame["transaction_id"], frame["partition"])
        ]

    return frame


def add_labels(frame: pd.DataFrame, label_index: dict[str, dict[str, object]]) -> pd.DataFrame:
    frame = frame.copy()
    frame["scenario_id"] = frame["transaction_id"].map(
        lambda t: label_index.get(t, {}).get("scenario_id")
    )
    frame["scenario_type"] = frame["transaction_id"].map(
        lambda t: label_index.get(t, {}).get("scenario_type")
    )
    frame["is_injected_risk"] = frame["scenario_id"].notna()
    return frame


# ---------------------------------------------------------------------------
# Scoring and metrics
# ---------------------------------------------------------------------------
def score_frame(artifact: dict, frame: pd.DataFrame) -> pd.Series:
    """Return anomaly scores (higher = more unusual) for a feature frame."""
    matrix = feature_matrix(frame)
    transformed = artifact["imputer"].transform(matrix)
    raw = artifact["model"].score_samples(transformed)
    return pd.Series(-raw, index=frame.index, name="anomaly_score")


def compute_metrics(y_true, y_pred, scores=None) -> dict[str, object]:
    y_true = np.asarray(y_true).astype(int)
    y_pred = np.asarray(y_pred).astype(int)
    tn, fp, fn, tp = confusion_matrix(y_true, y_pred, labels=[0, 1]).ravel()
    negatives = int(tn + fp)
    positives = int(tp + fn)
    result = {
        "precision": round(float(precision_score(y_true, y_pred, zero_division=0)), 4),
        "recall": round(float(recall_score(y_true, y_pred, zero_division=0)), 4),
        "f1_score": round(float(f1_score(y_true, y_pred, zero_division=0)), 4),
        "false_positive_rate": round(float(fp / negatives), 4) if negatives else 0.0,
        "true_positives": int(tp),
        "false_positives": int(fp),
        "true_negatives": int(tn),
        "false_negatives": int(fn),
        "confusion_matrix": {"tn": int(tn), "fp": int(fp), "fn": int(fn), "tp": int(tp)},
        "support": {"positives": positives, "negatives": negatives, "total": len(y_true)},
        "flagged": int(y_pred.sum()),
    }
    if scores is not None and positives and negatives:
        result["average_precision_pr_auc"] = round(
            float(average_precision_score(y_true, np.asarray(scores))), 4
        )
    return result


def scenario_detection(frame: pd.DataFrame, predictions: pd.Series) -> dict[str, dict[str, object]]:
    """Episode-level and transaction-level detection rates per scenario family."""
    labelled = frame[frame["is_injected_risk"]].copy()
    labelled["flagged"] = predictions.reindex(labelled.index).astype(bool)
    result: dict[str, dict[str, object]] = {}
    for scenario_type, group in labelled.groupby("scenario_type"):
        episodes = group["scenario_id"].nunique()
        detected_episodes = group[group["flagged"]]["scenario_id"].nunique()
        result[str(scenario_type)] = {
            "episodes": int(episodes),
            "episodes_with_a_flagged_transaction": int(detected_episodes),
            "episode_detection_rate": round(detected_episodes / episodes, 4) if episodes else 0.0,
            "transactions": int(len(group)),
            "transactions_flagged": int(group["flagged"].sum()),
            "transaction_detection_rate": round(float(group["flagged"].mean()), 4) if len(group) else 0.0,
        }
    return result


def rule_comparison(test_frame: pd.DataFrame, customers: pd.DataFrame, predictions: pd.Series) -> dict[str, object]:
    """Compare rule-based monitoring with the model on the same test partition."""
    from core.services.rule_engine import run_rules

    transaction_dicts = test_frame.drop(columns=["scenario_id", "scenario_type"]).to_dict("records")
    alerts = run_rules(transaction_dicts, customers.to_dict("records"))

    per_rule: dict[str, dict[str, object]] = {}
    all_flagged: set[str] = set()
    for code in ["R1", "R2", "R3", "R4"]:
        rule_alerts = [a for a in alerts if a.rule_code == code]
        flagged = {txn for a in rule_alerts for txn in a.transaction_ids}
        all_flagged |= flagged
        mask = test_frame["transaction_id"].isin(flagged)
        metrics = compute_metrics(test_frame["is_injected_risk"], mask)
        per_rule[code] = {
            "alerts": len(rule_alerts),
            "transactions_flagged": int(mask.sum()),
            "precision": metrics["precision"],
            "recall": metrics["recall"],
            "f1_score": metrics["f1_score"],
            "false_positive_rate": metrics["false_positive_rate"],
        }

    rule_mask = test_frame["transaction_id"].isin(all_flagged)
    combined_metrics = compute_metrics(test_frame["is_injected_risk"], rule_mask | predictions)
    return {
        "per_rule": per_rule,
        "all_rules": {
            "alerts": len(alerts),
            "transactions_flagged": int(rule_mask.sum()),
            **{k: compute_metrics(test_frame["is_injected_risk"], rule_mask)[k]
               for k in ["precision", "recall", "f1_score", "false_positive_rate"]},
        },
        "isolation_forest": {
            **{k: compute_metrics(test_frame["is_injected_risk"], predictions)[k]
               for k in ["precision", "recall", "f1_score", "false_positive_rate"]},
        },
        "ml_or_rules_combined": combined_metrics,
        "ml_flags_overlapping_rule_flags": int((rule_mask & predictions.astype(bool)).sum()),
        "model_flags": int(predictions.sum()),
    }


# ---------------------------------------------------------------------------
# Training
# ---------------------------------------------------------------------------
def run_training(
    *,
    data_dir: str | Path = DEFAULT_DATA_DIR,
    artifacts_dir: str | Path = DEFAULT_ARTIFACTS_DIR,
    reports_dir: str | Path = DEFAULT_REPORTS_DIR,
    n_estimators: int = 200,
    contamination: str | float = "auto",
    random_state: int = RANDOM_STATE,
    write_artifacts: bool = True,
) -> dict[str, object]:
    data_dir = Path(data_dir)
    artifacts_dir = Path(artifacts_dir)
    reports_dir = Path(reports_dir)
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    reports_dir.mkdir(parents=True, exist_ok=True)

    dataset = load_dataset(data_dir)
    accounts = dataset["accounts"]
    labels = dataset["labels"]
    label_index = build_label_index(labels)

    features = build_feature_frame(dataset["transactions"], accounts)
    features = add_partitions(features, labels)
    features = add_labels(features, label_index)

    train = features[features["partition"] == "train"]
    validation = features[features["partition"] == "validation"]
    test = features[features["partition"] == "test"]

    baseline = train[~train["is_injected_risk"]]
    if len(baseline) < 100:
        raise RuntimeError(f"Not enough baseline training rows ({len(baseline)}).")

    imputer = SimpleImputer(strategy="median")
    x_train = imputer.fit_transform(feature_matrix(baseline))  # training only

    model = IsolationForest(
        n_estimators=n_estimators,
        contamination=contamination,
        random_state=random_state,
        n_jobs=1,
    )
    model.fit(x_train)

    # Threshold from NORMAL validation observations only (never the test set).
    validation_scores = -model.score_samples(imputer.transform(feature_matrix(validation)))
    normal_validation_scores = validation_scores[~validation["is_injected_risk"].to_numpy()]
    threshold = float(np.quantile(normal_validation_scores, 1.0 - FPR_TARGET))

    validation_predictions = pd.Series(validation_scores > threshold, index=validation.index)
    test_scores = -model.score_samples(imputer.transform(feature_matrix(test)))
    test_predictions = pd.Series(test_scores > threshold, index=test.index)

    val_metrics = compute_metrics(
        validation["is_injected_risk"], validation_predictions, validation_scores
    )
    test_metrics = compute_metrics(test["is_injected_risk"], test_predictions, test_scores)

    # Sanity check: decision_function must agree with the score direction.  Both are
    # reported so the two sklearn outputs are never mixed inconsistently.
    decision = model.decision_function(imputer.transform(feature_matrix(test)))
    decision_agreement = float(
        np.mean((np.asarray(test_scores) > threshold) == (decision < 0))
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
    ml_only = {t: detection[t] for t in ml_only_types if t in detection}
    extra_txns = int(sum(v["transactions"] for v in ml_only.values()))
    extra_flags = int(sum(v["transactions_flagged"] for v in ml_only.values()))

    baseline_frame = baseline.copy()
    fingerprint = dataset_fingerprint(data_dir)
    model_version = f"iforest-1.0-{sklearn.__version__.replace('.', '')}-{fingerprint[:8]}"
    trained_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

    baselines = feature_baseline(baseline_frame)
    rules = rule_comparison(test, dataset["customers"], test_predictions)

    report = {
        "generated_at": trained_at,
        "model_version": model_version,
        "model": "sklearn.ensemble.IsolationForest",
        "artifact": "ml/artifacts/isolation_forest.joblib",
        "metadata": "ml/artifacts/model_metadata.json",
        "dataset": {
            "directory": str(data_dir),
            "fingerprint_sha256": fingerprint,
            "transactions": int(len(features)),
            "scored_successful_transactions": int(len(features)),
            "baseline_training_transactions": int(len(baseline)),
            "labelled_scenario_transactions": int(features["is_injected_risk"].sum()),
        },
        "split": {
            "method": "chronological 70/15/15 by timestamp; scenario episodes kept intact",
            "train_rows": int(len(train)),
            "train_baseline_rows": int(len(baseline)),
            "validation_rows": int(len(validation)),
            "test_rows": int(len(test)),
            "cut_points": {
                "train_end": str(features["transaction_timestamp"].quantile(TRAIN_FRACTION)),
                "validation_end": str(features["transaction_timestamp"].quantile(VALIDATION_FRACTION)),
            },
        },
        "config": {
            "n_estimators": n_estimators,
            "contamination": contamination,
            "random_state": random_state,
            "max_samples": "auto",
            "features": FEATURE_COLUMNS,
        },
        "threshold": {
            "value": round(threshold, 8),
            "method": "99th percentile of validation NORMAL anomaly scores",
            "target_validation_false_positive_rate": FPR_TARGET,
            "score_definition": "anomaly_score = -score_samples(); higher means more unusual",
            "is_probability": False,
            "decision_function_agreement_on_test": round(decision_agreement, 4),
        },
        "metrics": {"validation": val_metrics, "test": test_metrics},
        "scenario_detection_test": detection,
        "additional_ml_only_scenarios": {
            "description": "Injected unusual scenarios not aligned with rules R1-R4.",
            "types": ml_only,
            "transactions": extra_txns,
            "transactions_flagged": extra_flags,
            "detection_rate": round(extra_flags / extra_txns, 4) if extra_txns else 0.0,
        },
        "rule_comparison_test": rules,
        "feature_baseline": baselines,
        "sklearn_version": sklearn.__version__,
        "limitations": LIMITATIONS,
    }

    artifact = {
        "model": model,
        "imputer": imputer,
        "feature_columns": FEATURE_COLUMNS,
        "threshold": threshold,
        "model_version": model_version,
        "feature_baseline": baselines,
        "sklearn_version": sklearn.__version__,
        "trained_at": trained_at,
        "dataset_fingerprint": fingerprint,
    }

    metadata = {
        "model_version": model_version,
        "model_type": "IsolationForest",
        "trained_at": trained_at,
        "dataset_fingerprint_sha256": fingerprint,
        "dataset_version": "1.0.0",
        "feature_names": FEATURE_COLUMNS,
        "feature_descriptions": FEATURE_DESCRIPTIONS,
        "training_samples": int(len(baseline)),
        "validation_samples": int(len(validation)),
        "test_samples": int(len(test)),
        "model_parameters": {
            "n_estimators": n_estimators,
            "contamination": contamination,
            "random_state": random_state,
            "max_samples": "auto",
        },
        "random_seed": random_state,
        "selected_threshold": round(threshold, 8),
        "threshold_method": "99th percentile of validation NORMAL anomaly scores (1% target FPR)",
        "evaluation_metrics": {"validation": val_metrics, "test": test_metrics},
        "scikit_learn_version": sklearn.__version__,
        "artifact_path": "ml/artifacts/isolation_forest.joblib",
    }

    if write_artifacts:
        joblib.dump(artifact, artifacts_dir / "isolation_forest.joblib")
        (artifacts_dir / "model_metadata.json").write_text(
            json.dumps(metadata, indent=2), encoding="utf-8"
        )
        write_evaluation_reports(report, reports_dir)

    return {"metadata": metadata, "report": report, "artifact": artifact, "features": features}


def write_evaluation_reports(report: dict[str, object], reports_dir: str | Path) -> dict[str, Path]:
    reports_dir = Path(reports_dir)
    reports_dir.mkdir(parents=True, exist_ok=True)
    json_path = reports_dir / "model_evaluation.json"
    txt_path = reports_dir / "model_evaluation.txt"

    json_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    metrics = report["metrics"]["test"]
    validation = report["metrics"]["validation"]
    rules = report["rule_comparison_test"]
    cm = metrics["confusion_matrix"]

    lines = [
        "PayGuard - Isolation Forest evaluation",
        "=" * 40,
        f"Model version        : {report['model_version']}",
        f"Generated at (UTC)   : {report['generated_at']}",
        f"Dataset fingerprint  : {report['dataset']['fingerprint_sha256']}",
        f"Scikit-learn         : {report['sklearn_version']}",
        "",
        "Training configuration",
        "-" * 40,
        f"Estimators           : {report['config']['n_estimators']}",
        f"Contamination        : {report['config']['contamination']}",
        f"Random seed          : {report['config']['random_state']}",
        f"Features             : {', '.join(report['config']['features'])}",
        f"Baseline train rows  : {report['split']['train_baseline_rows']}",
        f"Validation rows      : {report['split']['validation_rows']}",
        f"Test rows            : {report['split']['test_rows']}",
        f"Threshold            : {report['threshold']['value']:.8f}",
        f"Threshold method     : {report['threshold']['method']}",
        "",
        "Test-set performance (ground-truth scenario labels, evaluation only)",
        "-" * 40,
        f"Precision            : {metrics['precision']:.4f}",
        f"Recall               : {metrics['recall']:.4f}",
        f"F1 score             : {metrics['f1_score']:.4f}",
        f"False-positive rate  : {metrics['false_positive_rate']:.4f}",
        f"Average precision    : {metrics.get('average_precision_pr_auc', 'n/a')}",
        f"Confusion matrix     : TN={cm['tn']} FP={cm['fp']} FN={cm['fn']} TP={cm['tp']}",
        "",
        f"Validation at threshold: precision={validation['precision']:.4f} "
        f"recall={validation['recall']:.4f} f1={validation['f1_score']:.4f} "
        f"FPR={validation['false_positive_rate']:.4f}",
        "",
        "Rule comparison on the same test partition",
        "-" * 40,
    ]
    for code in ["R1", "R2", "R3", "R4"]:
        entry = rules["per_rule"][code]
        lines.append(
            f"{code}: alerts={entry['alerts']:>3}  precision={entry['precision']:.3f}  "
            f"recall={entry['recall']:.3f}  f1={entry['f1_score']:.3f}  fpr={entry['false_positive_rate']:.3f}"
        )
    lines += [
        f"R1-R4 combined       : precision={rules['all_rules']['precision']:.4f} "
        f"recall={rules['all_rules']['recall']:.4f} f1={rules['all_rules']['f1_score']:.4f} "
        f"fpr={rules['all_rules']['false_positive_rate']:.4f}",
        f"Isolation Forest     : precision={rules['isolation_forest']['precision']:.4f} "
        f"recall={rules['isolation_forest']['recall']:.4f} f1={rules['isolation_forest']['f1_score']:.4f} "
        f"fpr={rules['isolation_forest']['false_positive_rate']:.4f}",
        f"ML or rules combined : precision={rules['ml_or_rules_combined']['precision']:.4f} "
        f"recall={rules['ml_or_rules_combined']['recall']:.4f} "
        f"f1={rules['ml_or_rules_combined']['f1_score']:.4f} "
        f"fpr={rules['ml_or_rules_combined']['false_positive_rate']:.4f}",
        "",
        "Detection by scenario family (test partition)",
        "-" * 40,
    ]
    for name, entry in report["scenario_detection_test"].items():
        lines.append(
            f"{name:<32} episodes={entry['episodes']:>3} "
            f"episode_detection={entry['episode_detection_rate']:.3f} "
            f"transaction_detection={entry['transaction_detection_rate']:.3f}"
        )
    extra = report["additional_ml_only_scenarios"]
    lines += [
        "",
        f"ML-only (non-rule) scenarios flagged: {extra['transactions_flagged']}/{extra['transactions']} "
        f"({extra['detection_rate']:.3f})",
        "",
        "Limitations",
        "-" * 40,
    ]
    lines += [f"- {item}" for item in report["limitations"]]
    txt_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"json": json_path, "txt": txt_path}


def main() -> int:
    parser = argparse.ArgumentParser(description="Train the PayGuard Isolation Forest model.")
    parser.add_argument("--data-dir", default=str(DEFAULT_DATA_DIR))
    parser.add_argument("--artifacts-dir", default=str(DEFAULT_ARTIFACTS_DIR))
    parser.add_argument("--reports-dir", default=str(DEFAULT_REPORTS_DIR))
    parser.add_argument("--n-estimators", type=int, default=200)
    parser.add_argument("--random-state", type=int, default=RANDOM_STATE)
    args = parser.parse_args()

    result = run_training(
        data_dir=args.data_dir,
        artifacts_dir=args.artifacts_dir,
        reports_dir=args.reports_dir,
        n_estimators=args.n_estimators,
        random_state=args.random_state,
    )
    metrics = result["metadata"]["evaluation_metrics"]["test"]
    print("Training complete:", result["metadata"]["model_version"])
    print(
        f"Test precision={metrics['precision']:.4f} recall={metrics['recall']:.4f} "
        f"f1={metrics['f1_score']:.4f} fpr={metrics['false_positive_rate']:.4f}"
    )
    print(f"Threshold={result['metadata']['selected_threshold']:.8f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
