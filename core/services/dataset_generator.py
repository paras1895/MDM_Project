"""Synthetic PayGuard banking dataset generator.

This module is intentionally free of Django imports so that it can be used by
standalone scripts, tests and the ML pipeline.  It produces four CSV files plus
a manifest:

    data/synthetic/customers.csv
    data/synthetic/accounts.csv
    data/synthetic/transactions.csv
    data/synthetic/scenario_labels.csv      (ground truth, evaluation only)
    data/synthetic/dataset_manifest.json

Every record is fictional.  The same seed always produces the same dataset
(names are produced by Faker, whose output can change between Faker versions,
so the manifest records the Faker version used).
"""

from __future__ import annotations

import hashlib
import json
import random
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone as dt_timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from faker import Faker

IST = dt_timezone(timedelta(hours=5, minutes=30))
DEFAULT_START = datetime(2026, 9, 1, 0, 0, 0, tzinfo=IST)

KYC_STATUSES = ["VERIFIED", "PENDING", "EXPIRED", "REVIEW_REQUIRED"]
KYC_WEIGHTS = [0.86, 0.045, 0.04, 0.055]

ACCOUNT_TYPES = ["SAVINGS", "CURRENT", "SALARY"]
ACCOUNT_TYPE_WEIGHTS = [0.70, 0.18, 0.12]

ACCOUNT_STATUSES = ["ACTIVE", "DORMANT", "FROZEN"]
ACCOUNT_STATUS_WEIGHTS = [0.94, 0.04, 0.02]

DEBIT_TYPES = ["UPI", "NEFT", "IMPS", "CARD", "ATM"]
CREDIT_TYPES = ["UPI", "NEFT", "IMPS", "SALARY"]

CHANNELS = ["MOBILE", "NET_BANKING", "ATM", "POS", "BRANCH"]
CHANNEL_WEIGHTS = [0.46, 0.24, 0.11, 0.13, 0.06]

STATUSES = ["SUCCESS", "FAILED", "REVERSED"]
STATUS_WEIGHTS = [0.945, 0.040, 0.015]

# Relative weights of scenario families for the default 450 episodes.
SCENARIO_DISTRIBUTION = {
    "KYC_VERIFICATION_GAP": 100,
    "TRANSACTION_BURST": 100,
    "RAPID_FUND_MOVEMENT": 100,
    "SHARED_DEVICE": 100,
    "ADDITIONAL_UNUSUAL": 50,
}

EXTRA_SCENARIO_TYPES = [
    "LARGE_AMOUNT",
    "ODD_HOURS_ACTIVITY",
    "ROUND_AMOUNT_TRANSFER",
    "DORMANT_ACCOUNT_REACTIVATION",
    "HIGH_VELOCITY_BELOW_RULE",
    "NEW_DEVICE_ACTIVITY",
]


@dataclass
class ScenarioLabel:
    scenario_id: str
    scenario_type: str
    rule_hint: str
    customer_id: str
    account_id: str
    device_id: str
    start_time: datetime
    end_time: datetime
    temp_transaction_ids: list[str] = field(default_factory=list)
    description: str = ""

    def as_row(self, id_map: dict[str, str]) -> dict[str, Any]:
        tx_ids = [id_map[t] for t in self.temp_transaction_ids]
        return {
            "scenario_id": self.scenario_id,
            "scenario_type": self.scenario_type,
            "rule_hint": self.rule_hint,
            "is_injected_risk": True,
            "customer_id": self.customer_id,
            "account_id": self.account_id,
            "device_id": self.device_id,
            "transaction_ids": ";".join(tx_ids),
            "transaction_count": len(tx_ids),
            "start_time": self.start_time.isoformat(),
            "end_time": self.end_time.isoformat(),
            "description": self.description,
        }


def _weighted(rng: random.Random, values: list[str], weights: list[float]) -> str:
    return rng.choices(values, weights=weights, k=1)[0]


def _money(value: float) -> float:
    return round(float(value) + 1e-9, 2)


class _Builder:
    """Collects rows that have not yet received their final transaction id."""

    def __init__(self, accounts: list[dict[str, Any]], rng: random.Random):
        self.rows: list[dict[str, Any]] = []
        self.labels: list[ScenarioLabel] = []
        self.accounts = accounts
        self.rng = rng
        self._account_ids = [a["account_id"] for a in accounts]

    # -- helpers ---------------------------------------------------------
    def counterparty(self, own_account: str) -> str:
        for _ in range(10):
            other = self.rng.choice(self._account_ids)
            if other != own_account:
                return other
        return self.rng.choice(self._account_ids)

    def add_transaction(
        self,
        *,
        customer: dict[str, Any],
        account: dict[str, Any],
        timestamp: datetime,
        direction: str,
        amount: float,
        status: str = "SUCCESS",
        device_id: str | None = None,
        transaction_type: str | None = None,
        channel: str | None = None,
    ) -> str:
        rng = self.rng
        if direction == "DEBIT":
            sender, receiver = account["account_id"], self.counterparty(account["account_id"])
            allowed_types = DEBIT_TYPES
            default_channel = "MOBILE"
        else:
            sender, receiver = self.counterparty(account["account_id"]), account["account_id"]
            allowed_types = CREDIT_TYPES
            default_channel = "NET_BANKING"

        temp_id = f"R{len(self.rows):06d}"
        self.rows.append(
            {
                "_tmp": temp_id,
                "customer_id": customer["customer_id"],
                "account_id": account["account_id"],
                "transaction_timestamp": timestamp,
                "transaction_type": transaction_type or rng.choice(allowed_types),
                "transaction_direction": direction,
                "amount": _money(amount),
                "sender_account": sender,
                "receiver_account": receiver,
                "device_id": device_id or customer["primary_device"],
                "channel": channel
                or (default_channel if rng.random() < 0.7 else _weighted(rng, CHANNELS, CHANNEL_WEIGHTS)),
                "transaction_status": status,
            }
        )
        return temp_id

    def add_label(
        self,
        scenario_type: str,
        rule_hint: str,
        customer: dict[str, Any],
        account: dict[str, Any],
        tx_ids: list[str],
        description: str,
        device_id: str | None = None,
    ) -> None:
        if not tx_ids:
            return
        scenario_id = f"SCN{len(self.labels) + 1:04d}"
        times = [r["transaction_timestamp"] for r in self.rows if r["_tmp"] in set(tx_ids)]
        self.labels.append(
            ScenarioLabel(
                scenario_id=scenario_id,
                scenario_type=scenario_type,
                rule_hint=rule_hint,
                customer_id=customer["customer_id"],
                account_id=account["account_id"],
                device_id=device_id or customer["primary_device"],
                start_time=min(times),
                end_time=max(times),
                temp_transaction_ids=tx_ids,
                description=description,
            )
        )


def _business_timestamp(rng: random.Random, start: datetime, days: int) -> datetime:
    """Timestamp weighted towards banking hours, with a tail of night activity."""
    day = rng.randrange(days)
    if rng.random() < 0.06:  # night-time activity
        hour = rng.choice([0, 1, 2, 3, 4, 23])
    else:
        hour = rng.choices(
            list(range(24)),
            weights=[1, 1, 1, 1, 1, 2, 3, 5, 7, 9, 11, 12, 11, 9, 8, 8, 9, 10, 11, 10, 8, 6, 4, 2],
            k=1,
        )[0]
    return start + timedelta(
        days=day, hours=hour, minutes=rng.randrange(60), seconds=rng.randrange(60)
    )


def _normal_amount(rng: random.Random, direction: str) -> float:
    mu = 6.6 if direction == "DEBIT" else 7.1  # ~735 / ~1210 INR median
    value = float(np.random.default_rng(rng.randrange(2**32)).lognormal(mu, 1.05))
    if direction == "CREDIT" and rng.random() < 0.06:  # occasional salary-like credit
        value *= rng.uniform(4, 9)
    return _money(min(max(value, 10.0), 250_000.0))


def _gen_customers(rng: random.Random, fake: Faker, n_customers: int, start: datetime) -> list[dict[str, Any]]:
    statuses: list[str] = []
    for status, weight in zip(KYC_STATUSES, KYC_WEIGHTS):
        statuses.extend([status] * int(round(weight * n_customers)))
    while len(statuses) < n_customers:
        statuses.append("VERIFIED")
    statuses = statuses[:n_customers]
    rng.shuffle(statuses)

    customers = []
    for i in range(n_customers):
        since = fake.date_between_dates(
            date_start=date(2014, 1, 1), date_end=(start - timedelta(days=45)).date()
        )
        kyc_status = statuses[i]
        if kyc_status == "VERIFIED":
            last_verified = fake.date_between_dates(
                date_start=start.date() - timedelta(days=700),
                date_end=start.date() - timedelta(days=5),
            )
        elif kyc_status in {"EXPIRED", "REVIEW_REQUIRED"}:
            last_verified = fake.date_between_dates(
                date_start=start.date() - timedelta(days=1500),
                date_end=start.date() - timedelta(days=400),
            )
        else:  # PENDING
            last_verified = None

        if kyc_status == "VERIFIED":
            risk = int(rng.betavariate(2, 5) * 100)
        else:
            risk = int(45 + rng.betavariate(2, 2) * 55)

        customers.append(
            {
                "customer_id": f"C{i + 1:03d}",
                "customer_name": fake.name(),
                "age": rng.randint(21, 72),
                "email": fake.unique.email(),
                "customer_since": since.isoformat(),
                "kyc_status": kyc_status,
                "kyc_last_verified": last_verified.isoformat() if last_verified else "",
                "customer_risk_score": min(risk, 100),
                "primary_device": f"DEV-{rng.randrange(16**6):06x}",
            }
        )
    return customers


def _gen_accounts(rng: random.Random, customers: list[dict[str, Any]], start: datetime) -> list[dict[str, Any]]:
    accounts: list[dict[str, Any]] = []
    next_id = 1001
    for customer in customers:
        n_accounts = 1 if rng.random() < 0.88 else 2
        for _ in range(n_accounts):
            accounts.append(
                {
                    "account_id": f"A{next_id}",
                    "customer_id": customer["customer_id"],
                    "account_type": _weighted(rng, ACCOUNT_TYPES, ACCOUNT_TYPE_WEIGHTS),
                    "account_status": _weighted(rng, ACCOUNT_STATUSES, ACCOUNT_STATUS_WEIGHTS),
                    "account_risk_score": min(int(rng.betavariate(2, 4) * 100), 100),
                    "currency": "INR",
                    "opened_on": (
                        start - timedelta(days=rng.randint(60, 2500))
                    ).date().isoformat(),
                }
            )
            next_id += 1
    return accounts


def _gen_normal_transactions(
    builder: _Builder,
    rng: random.Random,
    customers: list[dict[str, Any]],
    accounts_by_customer: dict[str, list[dict[str, Any]]],
    n_transactions: int,
    start: datetime,
    days: int,
) -> None:
    verified = [c for c in customers if c["kyc_status"] == "VERIFIED"]
    weights = [rng.paretovariate(1.6) for _ in verified]
    chosen = rng.choices(verified, weights=weights, k=n_transactions)
    for customer in chosen:
        account = rng.choice(accounts_by_customer[customer["customer_id"]])
        direction = "DEBIT" if rng.random() < 0.56 else "CREDIT"
        status = _weighted(rng, STATUSES, STATUS_WEIGHTS)
        device = customer["primary_device"]
        if rng.random() < 0.12:
            device = f"DEV-{rng.randrange(16**6):06x}"
        builder.add_transaction(
            customer=customer,
            account=account,
            timestamp=_business_timestamp(rng, start, days),
            direction=direction,
            amount=_normal_amount(rng, direction),
            status=status,
            device_id=device,
        )


def _gen_kyc_scenarios(builder, rng, customers, accounts_by_customer, n_episodes, start, days):
    non_verified = [c for c in customers if c["kyc_status"] != "VERIFIED"]
    if not non_verified or n_episodes == 0:
        return
    per_customer = max(1, n_episodes // len(non_verified))
    generated = 0
    idx = 0
    while generated < n_episodes:
        customer = non_verified[idx % len(non_verified)]
        idx += 1
        account = rng.choice(accounts_by_customer[customer["customer_id"]])
        direction = "DEBIT" if rng.random() < 0.7 else "CREDIT"
        temp = builder.add_transaction(
            customer=customer,
            account=account,
            timestamp=_business_timestamp(rng, start, days),
            direction=direction,
            amount=_normal_amount(rng, direction) * rng.uniform(1.0, 2.5),
        )
        builder.add_label(
            "KYC_VERIFICATION_GAP",
            "R1",
            customer,
            account,
            [temp],
            f"Transaction by {customer['customer_id']} whose KYC status is {customer['kyc_status']}.",
        )
        generated += 1
        if per_customer > 50:  # defensive guard, never hit with defaults
            break


def _gen_burst_scenarios(builder, rng, customers, accounts_by_customer, n_episodes, start, days):
    verified = [c for c in customers if c["kyc_status"] == "VERIFIED"]
    if not verified:
        return
    for _ in range(n_episodes):
        customer = rng.choice(verified)
        account = rng.choice(accounts_by_customer[customer["customer_id"]])
        t0 = _business_timestamp(rng, start, days)
        count = rng.randint(11, 14)
        offsets = sorted(rng.randint(0, 280) for _ in range(count))
        temp_ids = []
        for offset in offsets:
            temp_ids.append(
                builder.add_transaction(
                    customer=customer,
                    account=account,
                    timestamp=t0 + timedelta(seconds=offset),
                    direction="DEBIT",
                    amount=_money(rng.uniform(400, 9000)),
                    device_id=customer["primary_device"],
                    transaction_type="UPI",
                    channel="MOBILE",
                )
            )
        builder.add_label(
            "TRANSACTION_BURST",
            "R2",
            customer,
            account,
            temp_ids,
            f"{count} outgoing transactions by {customer['customer_id']} inside a five-minute window.",
        )


def _gen_rapid_movement_scenarios(builder, rng, customers, accounts_by_customer, n_episodes, start, days):
    verified = [c for c in customers if c["kyc_status"] == "VERIFIED"]
    if not verified:
        return
    for _ in range(n_episodes):
        customer = rng.choice(verified)
        account = rng.choice(accounts_by_customer[customer["customer_id"]])
        t0 = _business_timestamp(rng, start, days)
        incoming = _money(rng.uniform(20_000, 60_000))
        temp_ids = [
            builder.add_transaction(
                customer=customer,
                account=account,
                timestamp=t0,
                direction="CREDIT",
                amount=incoming,
                transaction_type=rng.choice(["IMPS", "NEFT"]),
                channel="NET_BANKING",
            )
        ]
        target = incoming * rng.uniform(0.80, 0.95)
        parts = rng.randint(1, 3)
        weights = [rng.uniform(0.5, 1.5) for _ in range(parts)]
        total_weight = sum(weights)
        offsets = sorted(rng.randint(60, 1500) for _ in range(parts))
        for offset, weight in zip(offsets, weights):
            amount = _money(target * weight / total_weight)
            temp_ids.append(
                builder.add_transaction(
                    customer=customer,
                    account=account,
                    timestamp=t0 + timedelta(seconds=offset),
                    direction="DEBIT",
                    amount=amount,
                    transaction_type=rng.choice(["UPI", "IMPS", "NEFT"]),
                    channel="NET_BANKING",
                )
            )
        builder.add_label(
            "RAPID_FUND_MOVEMENT",
            "R3",
            customer,
            account,
            temp_ids,
            f"INR {incoming:,.2f} received and at least 80% moved out within 30 minutes.",
        )


def _gen_shared_device_scenarios(builder, rng, customers, accounts_by_customer, n_episodes, start, days):
    verified = [c for c in customers if c["kyc_status"] == "VERIFIED"]
    if len(verified) < 5 or n_episodes == 0:
        return
    for i in range(n_episodes):
        group = rng.sample(verified, rng.randint(4, 6))
        device = f"DEV-SH{i + 1:03d}{(i * 7919) % 97:02d}"
        t0 = _business_timestamp(rng, start, days)
        temp_ids = []
        for member in group:
            account = rng.choice(accounts_by_customer[member["customer_id"]])
            temp_ids.append(
                builder.add_transaction(
                    customer=member,
                    account=account,
                    timestamp=t0 + timedelta(seconds=rng.randint(0, 20 * 3600)),
                    direction="DEBIT" if rng.random() < 0.6 else "CREDIT",
                    amount=_normal_amount(rng, "DEBIT"),
                    device_id=device,
                )
            )
        builder.add_label(
            "SHARED_DEVICE",
            "R4",
            group[0],
            accounts_by_customer[group[0]["customer_id"]][0],
            temp_ids,
            f"{len(group)} distinct customers used device {device} within 24 hours.",
            device_id=device,
        )


def _gen_additional_scenarios(builder, rng, customers, accounts_by_customer, n_episodes, start, days):
    """Unusual behaviour deliberately *not* aligned with rules R1-R4."""
    verified = [c for c in customers if c["kyc_status"] == "VERIFIED"]
    if not verified or n_episodes == 0:
        return

    for i in range(n_episodes):
        kind = EXTRA_SCENARIO_TYPES[i % len(EXTRA_SCENARIO_TYPES)]
        customer = rng.choice(verified)
        account = rng.choice(accounts_by_customer[customer["customer_id"]])
        t0 = _business_timestamp(rng, start, days)
        temp_ids: list[str] = []

        if kind == "LARGE_AMOUNT":
            big = _money(rng.uniform(180_000, 900_000))
            temp_ids.append(
                builder.add_transaction(
                    customer=customer, account=account, timestamp=t0,
                    direction="DEBIT", amount=big, transaction_type="RTGS", channel="BRANCH",
                )
            )
            description = f"Single unusually large outgoing payment of INR {big:,.2f}."
        elif kind == "ODD_HOURS_ACTIVITY":
            base = t0.replace(hour=rng.choice([1, 2, 3, 4]), minute=rng.randrange(60), second=0)
            for offset in range(rng.randint(2, 4)):
                temp_ids.append(
                    builder.add_transaction(
                        customer=customer, account=account,
                        timestamp=base + timedelta(minutes=rng.randint(0, 25)),
                        direction="DEBIT", amount=_money(rng.uniform(8_000, 25_000)),
                        channel="MOBILE",
                    )
                )
            description = "Multiple payments during the 01:00-04:00 low-activity window."
        elif kind == "ROUND_AMOUNT_TRANSFER":
            temp_ids.append(
                builder.add_transaction(
                    customer=customer, account=account, timestamp=t0,
                    direction="DEBIT", amount=float(rng.choice([50_000, 75_000, 100_000, 150_000])),
                    transaction_type="NEFT", channel="NET_BANKING",
                )
            )
            description = "Large perfectly round transfer amount."
        elif kind == "DORMANT_ACCOUNT_REACTIVATION":
            account = dict(account)
            account["account_status"] = "DORMANT"
            temp_ids.append(
                builder.add_transaction(
                    customer=customer, account=account, timestamp=t0,
                    direction="DEBIT", amount=_money(rng.uniform(60_000, 180_000)),
                    transaction_type="NEFT", channel="NET_BANKING",
                )
            )
            description = "Dormant account suddenly used for a high-value transfer."
        elif kind == "HIGH_VELOCITY_BELOW_RULE":
            count = rng.randint(6, 9)
            offsets = sorted(rng.randint(0, 1500) for _ in range(count))
            for offset in offsets:
                temp_ids.append(
                    builder.add_transaction(
                        customer=customer, account=account,
                        timestamp=t0 + timedelta(seconds=offset),
                        direction="DEBIT", amount=_money(rng.uniform(500, 3000)),
                        channel="MOBILE",
                    )
                )
            description = ("Elevated but sub-threshold transaction frequency "
                           "(below the R2 five-minute count threshold).")
        else:  # NEW_DEVICE_ACTIVITY
            device = f"DEV-NEW{i + 1:03d}{(i * 104729) % 89:02d}"
            for _ in range(rng.randint(1, 2)):
                temp_ids.append(
                    builder.add_transaction(
                        customer=customer, account=account,
                        timestamp=t0 + timedelta(minutes=rng.randint(0, 120)),
                        direction="DEBIT", amount=_money(rng.uniform(15_000, 45_000)),
                        device_id=device, channel="MOBILE",
                    )
                )
            description = "High-value transaction from a device never seen for the customer."

        builder.add_label(kind, "", customer, account, temp_ids, description)


def _scenario_counts(n_scenarios: int) -> dict[str, int]:
    total_weight = sum(SCENARIO_DISTRIBUTION.values())
    counts = {
        key: int(round(n_scenarios * weight / total_weight))
        for key, weight in SCENARIO_DISTRIBUTION.items()
    }
    # Correct rounding drift on the largest bucket.
    drift = n_scenarios - sum(counts.values())
    counts["ADDITIONAL_UNUSUAL"] += drift
    return counts


def generate_dataset(
    *,
    seed: int = 42,
    n_customers: int = 200,
    n_transactions: int = 10_000,
    simulation_days: int = 30,
    n_scenarios: int = 450,
    start: datetime | None = None,
) -> dict[str, Any]:
    """Generate the dataset in memory. Returns a dict of frames + manifest data."""
    start = start or DEFAULT_START
    if start.tzinfo is None:
        start = start.replace(tzinfo=IST)

    rng = random.Random(seed)
    np.random.seed(seed)
    fake = Faker("en_IN")
    Faker.seed(seed)
    fake.seed_instance(seed)

    customers = _gen_customers(rng, fake, n_customers, start)
    accounts = _gen_accounts(rng, customers, start)
    accounts_by_customer: dict[str, list[dict[str, Any]]] = {}
    for account in accounts:
        accounts_by_customer.setdefault(account["customer_id"], []).append(account)

    builder = _Builder(accounts, rng)
    counts = _scenario_counts(n_scenarios)

    _gen_kyc_scenarios(builder, rng, customers, accounts_by_customer,
                       counts["KYC_VERIFICATION_GAP"], start, simulation_days)
    _gen_burst_scenarios(builder, rng, customers, accounts_by_customer,
                         counts["TRANSACTION_BURST"], start, simulation_days)
    _gen_rapid_movement_scenarios(builder, rng, customers, accounts_by_customer,
                                  counts["RAPID_FUND_MOVEMENT"], start, simulation_days)
    _gen_shared_device_scenarios(builder, rng, customers, accounts_by_customer,
                                 counts["SHARED_DEVICE"], start, simulation_days)
    _gen_additional_scenarios(builder, rng, customers, accounts_by_customer,
                              counts["ADDITIONAL_UNUSUAL"], start, simulation_days)

    injected_rows = len(builder.rows)
    if injected_rows > n_transactions:
        raise ValueError(
            f"{injected_rows} scenario transactions exceed the requested total of {n_transactions}."
        )
    _gen_normal_transactions(builder, rng, customers, accounts_by_customer,
                             n_transactions - injected_rows, start, simulation_days)

    # Chronological ordering and final identifiers.
    builder.rows.sort(key=lambda r: (r["transaction_timestamp"], r["_tmp"]))
    id_map: dict[str, str] = {}
    for index, row in enumerate(builder.rows, start=1):
        final_id = f"TXN{index:07d}"
        id_map[row["_tmp"]] = final_id
        row["transaction_id"] = final_id

    transactions_df = pd.DataFrame(builder.rows).drop(columns=["_tmp"])
    transactions_df = transactions_df[
        [
            "transaction_id",
            "account_id",
            "customer_id",
            "transaction_timestamp",
            "transaction_type",
            "transaction_direction",
            "amount",
            "sender_account",
            "receiver_account",
            "device_id",
            "channel",
            "transaction_status",
        ]
    ]
    transactions_df["transaction_timestamp"] = transactions_df["transaction_timestamp"].map(
        lambda ts: ts.isoformat()
    )

    # Attach scenario membership as a separate ground-truth table.
    label_rows = []
    tx_to_scenario: dict[str, str] = {}
    for label in builder.labels:
        row = label.as_row(id_map)
        label_rows.append(row)
        for tx_id in row["transaction_ids"].split(";"):
            if tx_id:
                tx_to_scenario[tx_id] = label.scenario_id
    labels_df = pd.DataFrame(label_rows)

    customers_df = pd.DataFrame(customers).drop(columns=["primary_device"])
    accounts_df = pd.DataFrame(accounts).drop(columns=["opened_on"])

    manifest = {
        "dataset_name": "PayGuard synthetic banking dataset",
        "dataset_version": "1.0.0",
        "synthetic": True,
        "licence": "Generated for this academic project; no real customer data.",
        "seed": seed,
        "generation_config": {
            "customers": n_customers,
            "transactions": n_transactions,
            "simulation_days": simulation_days,
            "scenarios": n_scenarios,
            "start": start.isoformat(),
            "timezone": "Asia/Kolkata (UTC+05:30)",
        },
        "counts": {
            "customers": int(len(customers_df)),
            "accounts": int(len(accounts_df)),
            "transactions": int(len(transactions_df)),
            "scenario_episodes": int(len(labels_df)),
            "scenario_transactions": int(len(tx_to_scenario)),
            "normal_transactions": int(len(transactions_df) - len(tx_to_scenario)),
        },
        "kyc_status_distribution": customers_df["kyc_status"].value_counts().to_dict(),
        "account_status_distribution": accounts_df["account_status"].value_counts().to_dict(),
        "transaction_direction_distribution": transactions_df["transaction_direction"].value_counts().to_dict(),
        "transaction_status_distribution": transactions_df["transaction_status"].value_counts().to_dict(),
        "scenario_distribution": labels_df["scenario_type"].value_counts().to_dict(),
        "amount_summary": {
            "total_inr": round(float(transactions_df["amount"].sum()), 2),
            "mean_inr": round(float(transactions_df["amount"].mean()), 2),
            "median_inr": round(float(transactions_df["amount"].median()), 2),
            "max_inr": round(float(transactions_df["amount"].max()), 2),
        },
        "time_range": {
            "first": str(transactions_df["transaction_timestamp"].min()),
            "last": str(transactions_df["transaction_timestamp"].max()),
        },
        "software_versions": {
            "faker": __import__("faker").VERSION,
            "pandas": pd.__version__,
            "numpy": np.__version__,
        },
        "files": {},
        "notes": [
            "Ground-truth labels live in scenario_labels.csv and are never used as model features.",
            "All customer names, emails, accounts and devices are fictional.",
            "Only SUCCESS transactions count towards monitoring rules and ML features.",
        ],
    }

    return {
        "customers": customers_df,
        "accounts": accounts_df,
        "transactions": transactions_df,
        "labels": labels_df,
        "manifest": manifest,
        "transaction_scenarios": tx_to_scenario,
    }


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_dataset(dataset: dict[str, Any], output_dir: str | Path) -> dict[str, Any]:
    """Write the CSV files and the manifest. Returns the updated manifest."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    file_names = {
        "customers": "customers.csv",
        "accounts": "accounts.csv",
        "transactions": "transactions.csv",
        "labels": "scenario_labels.csv",
    }
    manifest = dataset["manifest"]
    for key, name in file_names.items():
        path = output_dir / name
        dataset[key].to_csv(path, index=False)
        manifest["files"][name] = {
            "rows": int(len(dataset[key])),
            "sha256": _sha256(path),
        }

    manifest["dataset_fingerprint"] = manifest["files"]["transactions.csv"]["sha256"]
    manifest["dataset_fingerprint_scope"] = "sha256 of transactions.csv"

    manifest_path = output_dir / "dataset_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=False), encoding="utf-8")
    return manifest


def generate_and_write(**kwargs) -> dict[str, Any]:
    output_dir = kwargs.pop("output_dir", None)
    dataset = generate_dataset(**kwargs)
    if output_dir is None:
        from django.conf import settings  # local import keeps the module Django-free

        output_dir = settings.PAYGUARD_DATA_DIR / "synthetic"
    manifest = write_dataset(dataset, output_dir)
    return {"dataset": dataset, "manifest": manifest, "output_dir": str(output_dir)}
