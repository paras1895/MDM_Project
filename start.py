#!/usr/bin/env python3
"""One-command setup and launch for PayGuard.

Usage (from the project folder, on any OS):

    python start.py            # set everything up, then run the server
    python start.py --no-server  # only prepare the project

The script is safe to run repeatedly:
  * creates .venv if it does not exist and installs requirements.txt
  * creates .env from .env.example with a random secret key (if missing)
  * runs migrations
  * generates the synthetic dataset + demo users (only when the database is empty)
  * trains the Isolation Forest model (only when no artifact exists)
  * runs rule + ML monitoring (only when there are no alerts yet)
  * starts the Django development server on http://127.0.0.1:8000

Requires Python 3.10+ and internet access for the first install. The UI loads
Bootstrap and Chart.js from CDNs, so the browser also needs internet access.
"""

from __future__ import annotations

import argparse
import os
import re
import secrets
import subprocess
import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent
VENV_DIR = PROJECT_DIR / ".venv"
ENV_FILE = PROJECT_DIR / ".env"
ENV_EXAMPLE = PROJECT_DIR / ".env.example"
MODEL_FILE = PROJECT_DIR / "ml" / "artifacts" / "isolation_forest.joblib"
DEFAULT_DEMO_PASSWORD = "PayGuard@2026"
MIN_PYTHON = (3, 10)


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def say(message: str = "") -> None:
    print(message, flush=True)


def step(message: str) -> None:
    say(f"\n==> {message}")


def info(message: str) -> None:
    say(f"    {message}")


def fail(message: str) -> "None":
    print(f"\n[ERROR] {message}", file=sys.stderr, flush=True)
    raise SystemExit(1)


def venv_python() -> Path:
    """Path to the Python interpreter inside .venv for this OS."""
    if os.name == "nt":
        return VENV_DIR / "Scripts" / "python.exe"
    return VENV_DIR / "bin" / "python"


def run(command: list[str], description: str) -> None:
    """Run a command in the project directory and stop with a clear error."""
    info(description)
    result = subprocess.run(command, cwd=PROJECT_DIR)
    if result.returncode != 0:
        fail(
            f"{description} failed (exit code {result.returncode}). "
            "Read the output above for the cause."
        )


# ---------------------------------------------------------------------------
# Setup steps
# ---------------------------------------------------------------------------
def ensure_supported_python() -> None:
    if sys.version_info < MIN_PYTHON:
        fail(
            f"Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]}+ is required, "
            f"but this is Python {sys.version.split()[0]}."
        )


def ensure_venv() -> Path:
    python = venv_python()
    if python.exists():
        info(f"Reusing virtual environment: {VENV_DIR}")
    else:
        step("Creating virtual environment (.venv)")
        run([sys.executable, "-m", "venv", str(VENV_DIR)], "Creating .venv")
        python = venv_python()
        if not python.exists():
            fail("Could not create the virtual environment. Is venv support installed?")
    return python


def install_requirements(python: Path) -> None:
    step("Installing Python packages from requirements.txt")
    info("This can take a few minutes on the first run.")
    run(
        [str(python), "-m", "pip", "install", "--disable-pip-version-check", "-r", "requirements.txt"],
        "pip install -r requirements.txt",
    )


def build_env_file() -> None:
    """Create .env on first run, with a random secret key and demo password."""
    if ENV_FILE.exists():
        info(".env already exists, keeping it")
        return

    if not ENV_EXAMPLE.exists():
        fail(".env.example is missing, so .env cannot be created.")

    step("Creating .env from .env.example")
    text = ENV_EXAMPLE.read_text(encoding="utf-8")
    text = re.sub(r"(?m)^\[TEMPLATE\]\s*$\n?", "", text, count=1)
    text = re.sub(
        r"(?m)^DJANGO_SECRET_KEY=.*$",
        lambda _match: "DJANGO_SECRET_KEY=" + secrets.token_urlsafe(50),
        text,
        count=1,
    )
    text = re.sub(
        r"(?m)^PAYGUARD_DEMO_PASSWORD=.*$",
        lambda _match: "PAYGUARD_DEMO_PASSWORD=" + DEFAULT_DEMO_PASSWORD,
        text,
        count=1,
    )
    ENV_FILE.write_text(text, encoding="utf-8")
    info(f"Wrote {ENV_FILE.name} (random DJANGO_SECRET_KEY, demo password set)")


def read_demo_password() -> str:
    """Read PAYGUARD_DEMO_PASSWORD from .env for the final banner."""
    value = ""
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            key, _, raw = line.strip().partition("=")
            if key == "PAYGUARD_DEMO_PASSWORD":
                value = raw.strip().strip('"').strip("'")
    return value or "(set in .env or printed during setup)"


def database_counts(python: Path) -> tuple[int, int]:
    """Return (transactions, alerts) from the database, 0,0 if unavailable."""
    code = (
        "import os, django;"
        "os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings');"
        "django.setup();"
        "from core.models import Transaction, Alert;"
        "print(Transaction.objects.count(), Alert.objects.count())"
    )
    result = subprocess.run(
        [str(python), "-c", code],
        cwd=PROJECT_DIR,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        fail(f"Could not read the database state:\n{result.stderr.strip()}")
    numbers = result.stdout.strip().split()
    return int(numbers[-2]), int(numbers[-1])


def prepare_data(python: Path) -> None:
    step("Applying database migrations")
    run([str(python), "manage.py", "migrate", "--noinput"], "python manage.py migrate")

    transactions, alerts = database_counts(python)

    if transactions == 0:
        step("Generating the synthetic dataset and demo users (seed 42)")
        info("200 customers, 10,000 transactions, 450 scenario episodes")
        run([str(python), "manage.py", "generate_demo_data"], "python manage.py generate_demo_data")
    else:
        info(f"Database already has {transactions:,} transactions, skipping data generation")

    if MODEL_FILE.exists():
        info("Model artifact found, skipping training")
    else:
        step("Training the Isolation Forest model")
        run([str(python), "manage.py", "train_anomaly_model"], "python manage.py train_anomaly_model")

    if alerts == 0:
        step("Running rules R1-R4 and ML monitoring")
        run([str(python), "manage.py", "run_monitoring"], "python manage.py run_monitoring")
    else:
        info(f"Database already has {alerts:,} alerts, skipping monitoring")


def start_server(python: Path, host: str, port: int) -> None:
    password = read_demo_password()
    say("\n" + "=" * 62)
    say("  PayGuard is ready")
    say("=" * 62)
    say(f"  URL      : http://{host}:{port}/")
    say("  Accounts : admin / officer / auditor")
    say(f"  Password : {password}")
    say("  Stop     : Ctrl+C")
    say("=" * 62)
    say("  Press Ctrl+C to stop the server.\n")

    try:
        subprocess.run(
            [str(python), "manage.py", "runserver", f"{host}:{port}"],
            cwd=PROJECT_DIR,
        )
    except KeyboardInterrupt:
        say("\nServer stopped.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Set up and run PayGuard.")
    parser.add_argument("--host", default="127.0.0.1", help="Server host (default 127.0.0.1).")
    parser.add_argument("--port", type=int, default=8000, help="Server port (default 8000).")
    parser.add_argument(
        "--no-server",
        action="store_true",
        help="Install and prepare everything, but do not start the server.",
    )
    args = parser.parse_args()

    say("PayGuard setup")
    say(f"Project folder: {PROJECT_DIR}")

    ensure_supported_python()
    build_env_file()
    python = ensure_venv()
    install_requirements(python)
    prepare_data(python)

    if args.no_server:
        say("\nSetup complete. Start the app with: python start.py")
        return

    start_server(python, args.host, args.port)


if __name__ == "__main__":
    main()
