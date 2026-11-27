"""Generate the synthetic PayGuard dataset and load it into the database."""

from __future__ import annotations

from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from core.services import demo_data
from core.services.dataset_generator import generate_dataset, write_dataset


class Command(BaseCommand):
    help = (
        "Generate the reproducible synthetic PayGuard dataset (customers, accounts, "
        "transactions, scenario labels) and import it into the database."
    )

    def add_arguments(self, parser):
        parser.add_argument("--seed", type=int, default=42, help="Random seed (default 42).")
        parser.add_argument("--customers", type=int, default=200, help="Number of customers.")
        parser.add_argument("--transactions", type=int, default=10_000, help="Transactions to generate.")
        parser.add_argument("--days", type=int, default=30, help="Simulated days.")
        parser.add_argument("--scenarios", type=int, default=450, help="Number of scenario episodes.")
        parser.add_argument(
            "--output-dir",
            default=str(Path(settings.PAYGUARD_DATA_DIR) / "synthetic"),
            help="Directory for the generated CSV files.",
        )
        parser.add_argument("--no-import", action="store_true", help="Only write CSV files.")
        parser.add_argument(
            "--reset",
            action="store_true",
            help="Delete existing customers/accounts/transactions/alerts before importing.",
        )
        parser.add_argument("--skip-users", action="store_true", help="Do not create demo users.")
        parser.add_argument(
            "--start",
            default="2026-09-01T00:00:00+05:30",
            help="Simulation start timestamp (ISO 8601 with offset).",
        )

    def handle(self, *args, **options):
        from datetime import datetime

        try:
            start = datetime.fromisoformat(options["start"])
        except ValueError as exc:
            raise CommandError(f"--start must be ISO 8601: {exc}") from exc

        self.stdout.write("Generating synthetic dataset...")
        dataset = generate_dataset(
            seed=options["seed"],
            n_customers=options["customers"],
            n_transactions=options["transactions"],
            simulation_days=options["days"],
            n_scenarios=options["scenarios"],
            start=start,
        )
        manifest = write_dataset(dataset, options["output_dir"])
        counts = manifest["counts"]
        self.stdout.write(self.style.SUCCESS(
            f"Generated {counts['customers']} customers, {counts['accounts']} accounts, "
            f"{counts['transactions']} transactions, {counts['scenario_episodes']} scenario episodes."
        ))
        self.stdout.write(f"Files written to {options['output_dir']}")
        self.stdout.write("Scenario distribution: " + ", ".join(
            f"{name}={count}" for name, count in manifest["scenario_distribution"].items()
        ))

        if options["no_import"]:
            self.stdout.write("Skipping database import (--no-import).")
        else:
            counts = demo_data.import_generated_dataset(dataset, reset=options["reset"])
            self.stdout.write(self.style.SUCCESS(
                f"Database now holds {counts['customers']} customers, {counts['accounts']} accounts, "
                f"{counts['transactions']} transactions."
            ))

        if not options["skip_users"]:
            info = demo_data.ensure_demo_users()
            self.stdout.write(self.style.SUCCESS("Demo users available:"))
            for user in info["users"]:
                verb = "created" if user["created"] else "already existed"
                self.stdout.write(f"  {user['role']:<8} {user['username']:<8} ({verb})")
            if info["password_was_generated"]:
                self.stdout.write(self.style.WARNING(
                    f"Demo password (generated, shown once): {info['password']}"
                ))
                self.stdout.write(
                    "Set PAYGUARD_DEMO_PASSWORD in .env to control this password."
                )
            elif any(user["created"] for user in info["users"]):
                self.stdout.write("Password taken from PAYGUARD_DEMO_PASSWORD.")

        self.stdout.write("")
        self.stdout.write("Next steps:")
        self.stdout.write("  python manage.py train_anomaly_model")
        self.stdout.write("  python manage.py run_monitoring")
