"""Train the Isolation Forest model from the synthetic dataset."""

from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError

from core.services import ml_service


class Command(BaseCommand):
    help = "Train (or retrain) the PayGuard Isolation Forest anomaly detection model."

    def handle(self, *args, **options):
        data_dir = ml_service.artifacts_dir().parent.parent / "data" / "synthetic"
        if not (data_dir / "transactions.csv").exists():
            raise CommandError(
                f"No dataset found at {data_dir}. Run 'python manage.py generate_demo_data' first."
            )
        self.stdout.write("Training Isolation Forest model...")
        metadata = ml_service.train_model()
        metrics = metadata["evaluation_metrics"]["test"]
        self.stdout.write(self.style.SUCCESS(f"Model trained: {metadata['model_version']}"))
        self.stdout.write(f"Training samples        : {metadata['training_samples']}")
        self.stdout.write(f"Selected threshold      : {metadata['selected_threshold']:.8f}")
        self.stdout.write(
            f"Test precision/recall   : {metrics['precision']:.4f} / {metrics['recall']:.4f}"
        )
        self.stdout.write(
            f"Test F1 / FPR           : {metrics['f1_score']:.4f} / {metrics['false_positive_rate']:.4f}"
        )
        self.stdout.write(f"Average precision (PR)  : {metrics.get('average_precision_pr_auc')}")
        self.stdout.write("Artifacts: ml/artifacts/isolation_forest.joblib, ml/artifacts/model_metadata.json")
