"""Tests for feature engineering, training, persistence and evaluation."""

from __future__ import annotations

import json
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import joblib
import pandas as pd
from django.test import SimpleTestCase

from core.services.dataset_generator import generate_dataset, write_dataset
from ml.evaluate_model import run_evaluation
from ml.feature_engineering import FEATURE_COLUMNS, build_feature_frame, feature_matrix
from ml.predict import load_artifact, score_transactions
from ml.train_model import run_training

FORBIDDEN_FEATURES = {
    "customer_id", "transaction_id", "device_id", "kyc_status", "account_id",
    "scenario_id", "scenario_type", "is_injected_risk", "transaction_direction",
}


class FeatureEngineeringTests(SimpleTestCase):
    def _frame(self):
        base = datetime(2026, 9, 1, 10, 0, tzinfo=timezone.utc)
        transactions = pd.DataFrame(
            [
                {
                    "transaction_id": f"T{i}",
                    "account_id": "A1",
                    "customer_id": "C1",
                    "transaction_timestamp": base + timedelta(minutes=20 * i),
                    "amount": 100.0 + i,
                    "transaction_status": "SUCCESS",
                    "transaction_direction": "DEBIT",
                }
                for i in range(5)
            ]
        )
        accounts = pd.DataFrame([{"account_id": "A1", "account_risk_score": 42}])
        return build_feature_frame(transactions, accounts)

    def test_expected_feature_columns(self):
        self.assertEqual(
            FEATURE_COLUMNS,
            [
                "transaction_amount",
                "transactions_count_rolling_1h",
                "account_risk_score",
                "seconds_since_previous_transaction",
            ],
        )

    def test_no_identifier_or_label_columns_in_feature_matrix(self):
        matrix = feature_matrix(self._frame())
        self.assertEqual(list(matrix.columns), FEATURE_COLUMNS)
        self.assertFalse(FORBIDDEN_FEATURES & set(matrix.columns))

    def test_rolling_count_and_gap(self):
        frame = self._frame()
        # Transactions are 20 minutes apart: the 4th still has three predecessors
        # inside the 60-minute window, and the 5th drops the first one.
        self.assertEqual(frame["transactions_count_rolling_1h"].tolist(), [1, 2, 3, 4, 4])
        gaps = frame["seconds_since_previous_transaction"].tolist()
        self.assertTrue(pd.isna(gaps[0]))
        self.assertEqual(gaps[1], 1200.0)
        self.assertEqual(frame["account_risk_score"].iloc[0], 42)
        self.assertEqual(frame["transaction_amount"].iloc[0], 100.0)

    def test_failed_transactions_are_excluded(self):
        frame = self._frame()
        transactions = pd.DataFrame(
            [
                {
                    "transaction_id": "T1", "account_id": "A1", "customer_id": "C1",
                    "transaction_timestamp": datetime(2026, 9, 1, tzinfo=timezone.utc),
                    "amount": 10, "transaction_status": "FAILED",
                },
                {
                    "transaction_id": "T2", "account_id": "A1", "customer_id": "C1",
                    "transaction_timestamp": datetime(2026, 9, 1, 1, tzinfo=timezone.utc),
                    "amount": 20, "transaction_status": "SUCCESS",
                },
            ]
        )
        accounts = pd.DataFrame([{"account_id": "A1", "account_risk_score": 10}])
        result = build_feature_frame(transactions, accounts)
        self.assertEqual(len(result), 1)
        self.assertEqual(result.iloc[0]["transaction_id"], "T2")


class TrainingPipelineTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        cls.data_dir = root / "data"
        cls.artifacts_dir = root / "artifacts"
        cls.reports_dir = root / "reports"

        dataset = generate_dataset(
            seed=7,
            n_customers=40,
            n_transactions=800,
            simulation_days=10,
            n_scenarios=60,
        )
        write_dataset(dataset, cls.data_dir)
        cls.dataset = dataset
        cls.result = run_training(
            data_dir=cls.data_dir,
            artifacts_dir=cls.artifacts_dir,
            reports_dir=cls.reports_dir,
        )
        cls.metadata = cls.result["metadata"]

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()
        super().tearDownClass()

    def test_artifacts_and_reports_are_written(self):
        self.assertTrue((self.artifacts_dir / "isolation_forest.joblib").exists())
        self.assertTrue((self.artifacts_dir / "model_metadata.json").exists())
        self.assertTrue((self.reports_dir / "model_evaluation.json").exists())
        self.assertTrue((self.reports_dir / "model_evaluation.txt").exists())

    def test_metadata_contents(self):
        metadata = self.metadata
        for key in [
            "model_version", "trained_at", "dataset_fingerprint_sha256", "feature_names",
            "training_samples", "model_parameters", "random_seed", "selected_threshold",
            "evaluation_metrics", "scikit_learn_version",
        ]:
            self.assertIn(key, metadata)
        self.assertEqual(metadata["feature_names"], FEATURE_COLUMNS)
        self.assertEqual(metadata["random_seed"], 42)
        self.assertGreater(metadata["training_samples"], 100)
        self.assertEqual(metadata["model_parameters"]["n_estimators"], 200)

    def test_ground_truth_labels_are_not_features(self):
        self.assertFalse(FORBIDDEN_FEATURES & set(self.metadata["feature_names"]))
        frame = self.result["features"]
        self.assertIn("is_injected_risk", frame.columns)
        self.assertNotIn("is_injected_risk", FEATURE_COLUMNS)

    def test_missing_values_are_imputed_from_training_data(self):
        artifact = joblib.load(self.artifacts_dir / "isolation_forest.joblib")
        frame = self.result["features"]
        transformed = artifact["imputer"].transform(feature_matrix(frame))
        self.assertFalse(pd.isna(transformed).any())

    def test_model_can_be_loaded_and_used_for_new_transactions(self):
        artifact = load_artifact(self.artifacts_dir)
        predictions = score_transactions(
            self.dataset["transactions"], self.dataset["accounts"], artifact
        )
        self.assertIn("anomaly_score", predictions.columns)
        self.assertIn("is_anomalous", predictions.columns)
        self.assertEqual(len(predictions), int((self.dataset["transactions"]["transaction_status"] == "SUCCESS").sum()))
        self.assertTrue(predictions["anomaly_score"].notna().all())

    def test_metrics_are_present_and_valid(self):
        test_metrics = self.metadata["evaluation_metrics"]["test"]
        for key in ["precision", "recall", "f1_score", "false_positive_rate",
                    "average_precision_pr_auc", "confusion_matrix"]:
            self.assertIn(key, test_metrics)
        for key in ["precision", "recall", "f1_score"]:
            self.assertGreaterEqual(test_metrics[key], 0.0)
            self.assertLessEqual(test_metrics[key], 1.0)

    def test_training_is_reproducible(self):
        repeat = run_training(
            data_dir=self.data_dir,
            artifacts_dir=self.artifacts_dir / "repeat",
            reports_dir=self.reports_dir / "repeat",
        )
        self.assertAlmostEqual(
            repeat["metadata"]["selected_threshold"],
            self.metadata["selected_threshold"],
            places=10,
        )
        self.assertEqual(
            repeat["metadata"]["evaluation_metrics"]["test"],
            self.metadata["evaluation_metrics"]["test"],
        )

    def test_saved_evaluation_reproduces_metrics(self):
        report = run_evaluation(
            data_dir=self.data_dir,
            artifacts_dir=self.artifacts_dir,
            reports_dir=self.reports_dir,
            write=False,
        )
        self.assertTrue(report["reproducibility_check"]["matches"])
        stored = json.loads((self.reports_dir / "model_evaluation.json").read_text())
        self.assertEqual(stored["metrics"]["test"], report["metrics"]["test"])

    def test_report_lists_rule_comparison(self):
        stored = json.loads((self.reports_dir / "model_evaluation.json").read_text())
        self.assertIn("rule_comparison_test", stored)
        for code in ["R1", "R2", "R3", "R4"]:
            self.assertIn(code, stored["rule_comparison_test"]["per_rule"])
        self.assertIn("limitations", stored)
