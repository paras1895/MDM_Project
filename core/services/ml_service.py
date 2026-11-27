"""Django integration for the Isolation Forest model.

Training itself lives in ``ml/train_model.py``; this module only loads the saved
artifact, scores transactions, creates explainable ML alerts and records runs.
"""

from __future__ import annotations

import json
import logging
import math
from datetime import datetime
from pathlib import Path

import pandas as pd
from django.conf import settings
from django.db import transaction as db_transaction

from core.models import Alert, BankAccount, Customer, ModelRun, Transaction
from core.services import audit_service
from ml.predict import ModelNotAvailable, explain_features, load_artifact, score_transactions

logger = logging.getLogger("payguard.ml")

METADATA_FILE = "model_metadata.json"
ARTIFACT_FILE = "isolation_forest.joblib"


# ---------------------------------------------------------------------------
# Model status
# ---------------------------------------------------------------------------
def artifacts_dir() -> Path:
    return Path(settings.PAYGUARD_ARTIFACTS_DIR)


def model_metadata() -> dict | None:
    path = artifacts_dir() / METADATA_FILE
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        logger.exception("Could not read model metadata from %s", path)
        return None


def model_available() -> bool:
    return (artifacts_dir() / ARTIFACT_FILE).exists() and model_metadata() is not None


def active_model_run() -> ModelRun | None:
    return ModelRun.objects.filter(is_active=True).first()


def train_model(*, created_by=None) -> dict:
    """Train with the ML pipeline, persist the artifact and record the run."""
    from ml.train_model import run_training

    result = run_training(
        data_dir=Path(settings.PAYGUARD_DATA_DIR) / "synthetic",
        artifacts_dir=artifacts_dir(),
        reports_dir=Path(settings.PAYGUARD_REPORTS_DIR),
    )
    metadata = result["metadata"]
    metrics = metadata["evaluation_metrics"]

    ModelRun.objects.update(is_active=False)
    ModelRun.objects.create(
        model_version=metadata["model_version"],
        dataset_fingerprint=metadata["dataset_fingerprint_sha256"],
        training_samples=metadata["training_samples"],
        features=metadata["feature_names"],
        params=metadata["model_parameters"],
        threshold=metadata["selected_threshold"],
        metrics=metrics,
        artifact_path=f"ml/artifacts/{ARTIFACT_FILE}",
        sklearn_version=metadata["scikit_learn_version"],
        created_by=created_by,
        is_active=True,
    )
    audit_service.log(
        user=created_by,
        action="MODEL_TRAINED",
        entity_type="ModelRun",
        entity_id=metadata["model_version"],
        details={
            "training_samples": metadata["training_samples"],
            "threshold": metadata["selected_threshold"],
            "test_metrics": metrics.get("test", {}),
        },
    )
    return metadata


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------
def score_all_transactions() -> pd.DataFrame:
    """Score every SUCCESS transaction and persist the score on each row.

    Returns the scored frame ordered by descending anomaly score. Raises
    ``ModelNotAvailable`` when no artifact exists.
    """
    artifact = load_artifact(artifacts_dir())

    transaction_rows = list(
        Transaction.objects.values(
            "transaction_id", "account_id", "customer_id", "transaction_timestamp",
            "transaction_type", "transaction_direction", "amount", "sender_account",
            "receiver_account", "device_id", "channel", "transaction_status",
        )
    )
    account_rows = list(BankAccount.objects.values("account_id", "account_risk_score"))
    if not transaction_rows:
        return pd.DataFrame()

    transactions_df = pd.DataFrame(transaction_rows)
    accounts_df = pd.DataFrame(account_rows)
    scored = score_transactions(transactions_df, accounts_df, artifact)

    updates = []
    for row in scored.itertuples(index=False):
        updates.append(
            Transaction(
                transaction_id=row.transaction_id,
                anomaly_score=float(row.anomaly_score),
                is_anomalous=bool(row.is_anomalous),
            )
        )
    Transaction.objects.bulk_update(updates, ["anomaly_score", "is_anomalous"], batch_size=1000)
    audit_service.log(
        action="ML_SCORING_COMPLETED",
        entity_type="Transaction",
        details={
            "scored": int(len(scored)),
            "flagged": int(scored["is_anomalous"].sum()),
            "threshold": artifact.get("threshold"),
            "model_version": artifact.get("model_version"),
        },
    )
    return scored


# ---------------------------------------------------------------------------
# Explainable ML alerts
# ---------------------------------------------------------------------------
def _severity_for(score: float, threshold: float) -> str:
    if threshold > 0 and score > threshold * 1.15:
        return Alert.Severity.HIGH
    return Alert.Severity.MEDIUM


def create_ml_alerts(scored: pd.DataFrame, *, limit: int | None = None) -> int:
    """Create one explainable alert per newly flagged transaction.

    Only transactions above the model threshold become alerts, and the alert is
    persisted once per transaction (dedupe key ``ML:<transaction_id>``), so running
    monitoring repeatedly does not duplicate alerts.
    """
    if scored is None or scored.empty:
        return 0
    artifact = load_artifact(artifacts_dir())
    threshold = float(artifact["threshold"])
    limit = settings.PAYGUARD_ML_ALERT_LIMIT if limit is None else limit

    flagged = scored[scored["is_anomalous"]].sort_values("anomaly_score", ascending=False)
    if flagged.empty:
        return 0

    existing = set(
        Alert.objects.filter(source=Alert.Source.ML).values_list("dedupe_key", flat=True)
    )
    candidate_rows = []
    for row in flagged.head(limit).itertuples(index=False):
        key = f"ML:{row.transaction_id}"
        if key not in existing:
            candidate_rows.append(row)
    if not candidate_rows:
        return 0

    txn_ids = [row.transaction_id for row in candidate_rows]
    transactions = Transaction.objects.in_bulk(txn_ids)
    customer_ids = {transactions[t].customer_id for t in txn_ids if t in transactions}
    customers = Customer.objects.in_bulk(list(customer_ids))

    created = 0
    for row in candidate_rows:
        txn = transactions.get(row.transaction_id)
        if txn is None:
            continue
        feature_values = {}
        for feature in [
            "transaction_amount",
            "transactions_count_rolling_1h",
            "account_risk_score",
            "seconds_since_previous_transaction",
        ]:
            raw = getattr(row, feature, None)
            if raw is None or (isinstance(raw, float) and math.isnan(raw)):
                feature_values[feature] = None
            else:
                feature_values[feature] = float(raw)
        explanations = explain_features(pd.Series(feature_values), artifact)
        elevated = [e for e in explanations if "above the" in e["comparison"]]
        elevated_text = "; ".join(
            f"{e['feature'].replace('_', ' ')} {e['value']:,.2f} is {e['comparison']}"
            for e in elevated
        )
        score = float(row.anomaly_score)
        explanation = (
            f"Isolation Forest assigned an anomaly score of {score:.4f} to transaction "
            f"{txn.transaction_id}, above the configured threshold of {threshold:.4f}. "
        )
        if elevated_text:
            explanation += f"Unusual feature values: {elevated_text}. "
        explanation += (
            "This is a statistical indication of unusual behaviour, not proof of fraud, and "
            "must be reviewed by a compliance officer."
        )

        with db_transaction.atomic():
            alert = Alert.objects.create(
                source=Alert.Source.ML,
                rule=None,
                customer=customers.get(txn.customer_id),
                account=txn.account,
                device_id=txn.device_id,
                severity=_severity_for(score, threshold),
                status=Alert.Status.NEW,
                title=f"ML anomaly - {txn.transaction_id} (score {score:.3f})",
                explanation=explanation,
                evidence={
                    "model_version": artifact.get("model_version"),
                    "anomaly_score": round(score, 6),
                    "threshold": round(threshold, 6),
                    "features": feature_values,
                    "feature_comparisons": explanations,
                    "transaction_ids": [txn.transaction_id],
                    "note": (
                        "Feature comparisons are descriptive, not causal. The score is not a "
                        "probability of fraud."
                    ),
                },
                threshold_snapshot={
                    "anomaly_threshold": round(threshold, 6),
                    "score_definition": "anomaly_score = -score_samples()",
                },
                rule_version=str(artifact.get("model_version", "")),
                anomaly_score=score,
                dedupe_key=f"ML:{txn.transaction_id}",
            )
            alert.transactions.set([txn])
            created += 1

    if created:
        audit_service.log(
            action="ML_ALERTS_CREATED",
            entity_type="Alert",
            details={
                "created": created,
                "threshold": threshold,
                "model_version": artifact.get("model_version"),
            },
        )
    return created


def score_and_alert() -> dict:
    """Score transactions with the saved model and create ML alerts."""
    if not model_available():
        return {"available": False, "scored": 0, "flagged": 0, "alerts_created": 0}
    scored = score_all_transactions()
    if scored.empty:
        return {"available": True, "scored": 0, "flagged": 0, "alerts_created": 0}
    created = create_ml_alerts(scored)
    return {
        "available": True,
        "scored": int(len(scored)),
        "flagged": int(scored["is_anomalous"].sum()),
        "alerts_created": created,
        "model_version": (model_metadata() or {}).get("model_version"),
    }


def ml_alert_explanations(alert: Alert) -> list[dict]:
    """Feature comparison rows stored on an ML alert."""
    return list((alert.evidence or {}).get("feature_comparisons", []))


def last_trained_display() -> str:
    metadata = model_metadata()
    if not metadata:
        return "Never"
    try:
        return datetime.fromisoformat(metadata["trained_at"]).astimezone().strftime("%d %b %Y, %H:%M")
    except (KeyError, ValueError):
        return "Unknown"


__all__ = [
    "ModelNotAvailable",
    "active_model_run",
    "create_ml_alerts",
    "ml_alert_explanations",
    "model_available",
    "model_metadata",
    "score_all_transactions",
    "score_and_alert",
    "train_model",
]
