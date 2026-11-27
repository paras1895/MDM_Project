"""Execute rule-based monitoring and ML scoring over stored transactions."""

from __future__ import annotations

import json

from django.core.management.base import BaseCommand

from core.models import Transaction
from core.services.monitoring import run_monitoring


class Command(BaseCommand):
    help = "Run rules R1-R4 and the Isolation Forest scorer, creating explainable alerts."

    def add_arguments(self, parser):
        parser.add_argument(
            "--no-ml", action="store_true", help="Skip Isolation Forest scoring."
        )

    def handle(self, *args, **options):
        if not Transaction.objects.exists():
            self.stderr.write("No transactions in the database. Run generate_demo_data first.")
            return
        summary = run_monitoring(score_ml=not options["no_ml"])
        self.stdout.write(self.style.SUCCESS("Monitoring complete."))
        self.stdout.write(json.dumps(summary, indent=2, default=str))
