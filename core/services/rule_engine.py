"""Rule engine for PayGuard.

Pure Python: no Django imports, so the rules can be unit-tested and reused by
the ML evaluation scripts.  Inputs are plain mappings (dicts or model rows
converted to dicts); outputs are alert candidates that the Django monitoring
service persists.

Only SUCCESS transactions are considered by any rule.

The four rules and their default thresholds are project configuration values.
They are inspired by common transaction-monitoring patterns, not RBI-prescribed
thresholds.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Mapping, Sequence

RULE_METADATA: dict[str, dict[str, str]] = {
    "R1": {
        "name": "Customer Verification Gap",
        "version": "1.0",
        "description": (
            "Flags transactions belonging to customers whose KYC status is PENDING, "
            "EXPIRED or REVIEW_REQUIRED. High-risk KYC states require enhanced due diligence."
        ),
        "rationale": "Regulated entities must not allow high-risk KYC states to transact without review.",
    },
    "R2": {
        "name": "Unusually High Transaction Frequency",
        "version": "1.0",
        "description": (
            "Flags customers making more than 10 successful outgoing transactions "
            "within a rolling five-minute window."
        ),
        "rationale": "Bursts of outgoing payments are a common mule / layering pattern.",
    },
    "R3": {
        "name": "Rapid Movement of Funds",
        "version": "1.0",
        "description": (
            "Flags an account that receives at least INR 20,000 and moves at least 80% "
            "of that amount out within 30 minutes."
        ),
        "rationale": "Immediate pass-through of received funds may indicate layering.",
    },
    "R4": {
        "name": "Shared Device Identification",
        "version": "1.0",
        "description": (
            "Flags a device ID used by four or more distinct customers within a rolling 24-hour window."
        ),
        "rationale": "Device sharing may indicate account aggregation or mule networks.",
    },
}

DEFAULT_RULE_CONFIG: dict[str, dict[str, Any]] = {
    "R1": {"kyc_statuses": ["PENDING", "EXPIRED", "REVIEW_REQUIRED"]},
    "R2": {"count_threshold": 10, "window_minutes": 5, "comparison": ">"},
    "R3": {
        "min_incoming_amount": 20_000.0,
        "movement_percent": 80.0,
        "window_minutes": 30,
    },
    "R4": {"min_distinct_customers": 4, "window_hours": 24},
}

SEVERITY_ORDER = {"HIGH": 3, "MEDIUM": 2, "LOW": 1}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _parse_ts(value: Any) -> datetime:
    if isinstance(value, datetime):
        ts = value
    elif hasattr(value, "to_pydatetime"):
        ts = value.to_pydatetime()
    elif isinstance(value, str):
        ts = datetime.fromisoformat(value.replace("Z", "+00:00"))
    else:
        raise TypeError(f"Unsupported timestamp value: {value!r}")
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(timezone.utc)


def _iso(ts: datetime) -> str:
    return ts.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def _is_success(row: Mapping[str, Any]) -> bool:
    return str(row.get("transaction_status", row.get("status", ""))).upper() == "SUCCESS"


def _direction(row: Mapping[str, Any]) -> str:
    value = row.get("transaction_direction", row.get("direction", ""))
    return str(value).upper()


def _get(row: Mapping[str, Any], key: str, default: Any = None) -> Any:
    if key in row:
        return row[key]
    if hasattr(row, key):
        return getattr(row, key)
    return default


def _normalise(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "transaction_id": str(_get(row, "transaction_id", "")),
        "customer_id": str(_get(row, "customer_id", "")),
        "account_id": str(_get(row, "account_id", "")),
        "timestamp": _parse_ts(_get(row, "transaction_timestamp", _get(row, "timestamp"))),
        "direction": _direction(row),
        "amount": float(_get(row, "amount", 0) or 0),
        "sender_account": str(_get(row, "sender_account", "") or ""),
        "receiver_account": str(_get(row, "receiver_account", "") or ""),
        "device_id": str(_get(row, "device_id", "") or ""),
        "transaction_type": str(_get(row, "transaction_type", "") or ""),
        "channel": str(_get(row, "channel", "") or ""),
        "raw": dict(row) if isinstance(row, dict) else {},
    }


@dataclass
class AlertCandidate:
    rule_code: str
    severity: str
    title: str
    explanation: str
    customer_id: str | None
    account_id: str | None
    transaction_ids: list[str]
    device_id: str = ""
    evidence: dict[str, Any] = field(default_factory=dict)
    threshold_snapshot: dict[str, Any] = field(default_factory=dict)
    rule_version: str = ""
    dedupe_key: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "rule_code": self.rule_code,
            "severity": self.severity,
            "title": self.title,
            "explanation": self.explanation,
            "customer_id": self.customer_id,
            "account_id": self.account_id,
            "transaction_ids": self.transaction_ids,
            "device_id": self.device_id,
            "evidence": self.evidence,
            "threshold_snapshot": self.threshold_snapshot,
            "rule_version": self.rule_version,
            "dedupe_key": self.dedupe_key,
        }


def _rule_setting(configs, code: str) -> tuple[bool, dict[str, Any], str]:
    """Resolve (enabled, config, version) for a rule."""
    entry = (configs or {}).get(code)
    if entry is None:
        return True, dict(DEFAULT_RULE_CONFIG[code]), RULE_METADATA[code]["version"]
    if isinstance(entry, Mapping) and "config" in entry:
        enabled = bool(entry.get("enabled", True))
        merged = {**DEFAULT_RULE_CONFIG[code], **(entry.get("config") or {})}
        version = str(entry.get("version") or RULE_METADATA[code]["version"])
        return enabled, merged, version
    return True, {**DEFAULT_RULE_CONFIG[code], **(entry or {})}, RULE_METADATA[code]["version"]


# ---------------------------------------------------------------------------
# R1 - Customer Verification Gap
# ---------------------------------------------------------------------------
def evaluate_r1(transactions, customers, config=None) -> list[AlertCandidate]:
    config = {**DEFAULT_RULE_CONFIG["R1"], **(config or {})}
    kyc_lookup = {
        str(_get(c, "customer_id")): str(_get(c, "kyc_status", "")) for c in customers
    }
    name_lookup = {
        str(_get(c, "customer_id")): str(_get(c, "customer_name", "")) for c in customers
    }
    flagged_statuses = {str(status).upper() for status in config["kyc_statuses"]}

    alerts: list[AlertCandidate] = []
    for row in transactions:
        if not _is_success(row):
            continue
        txn = _normalise(row)
        customer_id = txn["customer_id"]
        kyc_status = kyc_lookup.get(customer_id, "").upper()
        if kyc_status not in flagged_statuses:
            continue

        severity = "HIGH" if kyc_status in {"EXPIRED", "REVIEW_REQUIRED"} else "MEDIUM"
        name = name_lookup.get(customer_id, "")
        alerts.append(
            AlertCandidate(
                rule_code="R1",
                severity=severity,
                title=f"KYC verification gap - {customer_id}",
                explanation=(
                    f"Transaction associated with customer {customer_id}"
                    + (f" ({name})" if name else "")
                    + f" was flagged because the customer's KYC status is {kyc_status}."
                ),
                customer_id=customer_id,
                account_id=txn["account_id"],
                transaction_ids=[txn["transaction_id"]],
                device_id=txn["device_id"],
                evidence={
                    "customer_id": customer_id,
                    "customer_name": name,
                    "transaction_id": txn["transaction_id"],
                    "transaction_amount": txn["amount"],
                    "kyc_status": kyc_status,
                    "transaction_timestamp": _iso(txn["timestamp"]),
                    "reason": f"KYC status {kyc_status} is not VERIFIED.",
                },
                threshold_snapshot={
                    "kyc_statuses": sorted(flagged_statuses),
                    "observed_kyc_status": kyc_status,
                },
                rule_version=RULE_METADATA["R1"]["version"],
                dedupe_key=f"R1:{txn['transaction_id']}",
            )
        )
    return alerts


# ---------------------------------------------------------------------------
# R2 - Unusually high transaction frequency
# ---------------------------------------------------------------------------
def evaluate_r2(transactions, config=None) -> list[AlertCandidate]:
    config = {**DEFAULT_RULE_CONFIG["R2"], **(config or {})}
    threshold = int(config["count_threshold"])
    window = timedelta(minutes=float(config["window_minutes"]))
    comparison = str(config.get("comparison", ">"))

    def violates(count: int) -> bool:
        return count >= threshold if comparison == ">=" else count > threshold

    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in transactions:
        if not _is_success(row) or _direction(row) != "DEBIT":
            continue
        txn = _normalise(row)
        grouped.setdefault(txn["customer_id"], []).append(txn)

    alerts: list[AlertCandidate] = []
    for customer_id, rows in grouped.items():
        rows.sort(key=lambda r: (r["timestamp"], r["transaction_id"]))
        i = 0
        n = len(rows)
        while i < n:
            j = i
            while j + 1 < n and rows[j + 1]["timestamp"] - rows[i]["timestamp"] <= window:
                j += 1
            count = j - i + 1
            if violates(count):
                window_rows = rows[i : j + 1]
                total = sum(r["amount"] for r in window_rows)
                start, end = window_rows[0]["timestamp"], window_rows[-1]["timestamp"]
                severity = "HIGH" if count >= threshold * 1.5 else "MEDIUM"
                alerts.append(
                    AlertCandidate(
                        rule_code="R2",
                        severity=severity,
                        title=f"Transaction burst - {customer_id} ({count} in {int(window.total_seconds() // 60)} min)",
                        explanation=(
                            f"Customer {customer_id} made {count} successful outgoing transactions "
                            f"within a {int(window.total_seconds() // 60)}-minute rolling window, "
                            f"exceeding the configured threshold of more than {threshold}. "
                            f"Total value INR {total:,.2f} between "
                            f"{_iso(start)} and {_iso(end)}."
                        ),
                        customer_id=customer_id,
                        account_id=window_rows[0]["account_id"],
                        transaction_ids=[r["transaction_id"] for r in window_rows],
                        device_id=window_rows[0]["device_id"],
                        evidence={
                            "customer_id": customer_id,
                            "transaction_count": count,
                            "window_start": _iso(start),
                            "window_end": _iso(end),
                            "window_seconds": int((end - start).total_seconds()),
                            "total_amount": round(total, 2),
                            "threshold": threshold,
                            "comparison": comparison,
                            "transaction_ids": [r["transaction_id"] for r in window_rows],
                        },
                        threshold_snapshot={
                            "count_threshold": threshold,
                            "window_minutes": float(config["window_minutes"]),
                            "comparison": comparison,
                            "observed_count": count,
                        },
                        rule_version=RULE_METADATA["R2"]["version"],
                        dedupe_key=f"R2:{customer_id}:{_iso(start)}:{_iso(end)}:{count}",
                    )
                )
                i = j + 1
            else:
                i += 1
    return alerts


# ---------------------------------------------------------------------------
# R3 - Rapid movement of funds
# ---------------------------------------------------------------------------
def evaluate_r3(transactions, config=None) -> list[AlertCandidate]:
    config = {**DEFAULT_RULE_CONFIG["R3"], **(config or {})}
    min_incoming = float(config["min_incoming_amount"])
    movement_pct = float(config["movement_percent"])
    window = timedelta(minutes=float(config["window_minutes"]))

    incoming_by_account: dict[str, list[dict[str, Any]]] = {}
    outgoing_by_account: dict[str, list[dict[str, Any]]] = {}
    for row in transactions:
        if not _is_success(row):
            continue
        txn = _normalise(row)
        if txn["direction"] == "CREDIT":
            incoming_by_account.setdefault(txn["receiver_account"], []).append(txn)
        elif txn["direction"] == "DEBIT":
            outgoing_by_account.setdefault(txn["sender_account"], []).append(txn)

    alerts: list[AlertCandidate] = []
    for account_id, incoming_rows in incoming_by_account.items():
        outgoing = sorted(
            outgoing_by_account.get(account_id, []), key=lambda r: (r["timestamp"], r["transaction_id"])
        )
        for incoming in sorted(incoming_rows, key=lambda r: (r["timestamp"], r["transaction_id"])):
            if incoming["amount"] < min_incoming:
                continue
            window_end = incoming["timestamp"] + window
            candidates = [
                r
                for r in outgoing
                if incoming["timestamp"] < r["timestamp"] <= window_end
            ]
            if not candidates:
                continue

            target = incoming["amount"] * movement_pct / 100.0
            cumulative = 0.0
            selected: list[dict[str, Any]] = []
            for txn in candidates:
                selected.append(txn)
                cumulative += txn["amount"]
                if cumulative + 1e-9 >= target:
                    break

            if cumulative + 1e-9 < target:
                continue

            percentage = (cumulative / incoming["amount"]) * 100.0
            last_ts = selected[-1]["timestamp"]
            time_diff = int((last_ts - incoming["timestamp"]).total_seconds())
            alerts.append(
                AlertCandidate(
                    rule_code="R3",
                    severity="HIGH",
                    title=f"Rapid movement of funds - account {account_id}",
                    explanation=(
                        f"Account {account_id} received INR {incoming['amount']:,.2f} "
                        f"({incoming['transaction_id']}) and transferred out INR {cumulative:,.2f} "
                        f"({percentage:.2f}% of the incoming amount) within {time_diff} seconds, "
                        f"crossing the {movement_pct:.0f}% / {int(window.total_seconds() // 60)}-minute thresholds."
                    ),
                    customer_id=incoming["customer_id"],
                    account_id=account_id,
                    transaction_ids=[incoming["transaction_id"]] + [r["transaction_id"] for r in selected],
                    device_id=incoming["device_id"],
                    evidence={
                        "account_id": account_id,
                        "incoming_transaction_id": incoming["transaction_id"],
                        "incoming_amount": round(incoming["amount"], 2),
                        "incoming_timestamp": _iso(incoming["timestamp"]),
                        "outgoing_transaction_ids": [r["transaction_id"] for r in selected],
                        "outgoing_amount": round(cumulative, 2),
                        "percentage_moved": round(percentage, 2),
                        "time_difference_seconds": time_diff,
                        "thresholds": {
                            "min_incoming_amount": min_incoming,
                            "movement_percent": movement_pct,
                            "window_minutes": float(config["window_minutes"]),
                        },
                        "note": (
                            "Pattern match only: the outgoing transfers are not proven to have "
                            "moved the same funds."
                        ),
                    },
                    threshold_snapshot={
                        "min_incoming_amount": min_incoming,
                        "movement_percent": movement_pct,
                        "window_minutes": float(config["window_minutes"]),
                        "observed_percentage": round(percentage, 2),
                        "observed_incoming_amount": round(incoming["amount"], 2),
                    },
                    rule_version=RULE_METADATA["R3"]["version"],
                    dedupe_key=f"R3:{account_id}:{incoming['transaction_id']}",
                )
            )
    return alerts


# ---------------------------------------------------------------------------
# R4 - Shared device identification
# ---------------------------------------------------------------------------
def evaluate_r4(transactions, config=None) -> list[AlertCandidate]:
    config = {**DEFAULT_RULE_CONFIG["R4"], **(config or {})}
    min_customers = int(config["min_distinct_customers"])
    window = timedelta(hours=float(config["window_hours"]))

    by_device: dict[str, list[dict[str, Any]]] = {}
    for row in transactions:
        if not _is_success(row):
            continue
        txn = _normalise(row)
        if not txn["device_id"]:
            continue
        by_device.setdefault(txn["device_id"], []).append(txn)

    alerts: list[AlertCandidate] = []
    for device_id, rows in by_device.items():
        rows.sort(key=lambda r: (r["timestamp"], r["transaction_id"]))
        i = 0
        n = len(rows)
        while i < n:
            j = i
            while j + 1 < n and rows[j + 1]["timestamp"] - rows[i]["timestamp"] <= window:
                j += 1
            window_rows = rows[i : j + 1]
            distinct = sorted({r["customer_id"] for r in window_rows})
            if len(distinct) >= min_customers:
                start, end = window_rows[0]["timestamp"], window_rows[-1]["timestamp"]
                alerts.append(
                    AlertCandidate(
                        rule_code="R4",
                        severity="MEDIUM",
                        title=f"Shared device - {device_id} ({len(distinct)} customers)",
                        explanation=(
                            f"Device {device_id} was used by {len(distinct)} distinct customers "
                            f"({', '.join(distinct)}) within a rolling "
                            f"{int(window.total_seconds() // 3600)}-hour window between "
                            f"{_iso(start)} and {_iso(end)}. A shared device is not by itself "
                            f"suspicious, but it warrants review of the linked accounts."
                        ),
                        customer_id=distinct[0],
                        account_id=window_rows[0]["account_id"],
                        transaction_ids=[r["transaction_id"] for r in window_rows],
                        device_id=device_id,
                        evidence={
                            "device_id": device_id,
                            "customer_ids": distinct,
                            "distinct_customer_count": len(distinct),
                            "window_start": _iso(start),
                            "window_end": _iso(end),
                            "transaction_ids": [r["transaction_id"] for r in window_rows],
                            "note": "A shared device does not automatically imply suspicious behaviour.",
                        },
                        threshold_snapshot={
                            "min_distinct_customers": min_customers,
                            "window_hours": float(config["window_hours"]),
                            "observed_distinct_customers": len(distinct),
                        },
                        rule_version=RULE_METADATA["R4"]["version"],
                        dedupe_key=f"R4:{device_id}:{_iso(start)}:{len(distinct)}",
                    )
                )
                i = j + 1
            else:
                i += 1
    return alerts


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------
RULE_FUNCTIONS = {
    "R1": evaluate_r1,
    "R2": evaluate_r2,
    "R3": evaluate_r3,
    "R4": evaluate_r4,
}


def run_rules(
    transactions: Iterable[Mapping[str, Any]],
    customers: Sequence[Mapping[str, Any]] | None = None,
    configs: Mapping[str, Any] | None = None,
) -> list[AlertCandidate]:
    """Run every enabled rule and return de-duplicated alert candidates."""
    transactions = list(transactions)
    customers = list(customers or [])
    alerts: list[AlertCandidate] = []
    seen: set[str] = set()

    for code in ["R1", "R2", "R3", "R4"]:
        enabled, config, version = _rule_setting(configs, code)
        if not enabled:
            continue
        if code == "R1":
            produced = evaluate_r1(transactions, customers, config)
        else:
            produced = RULE_FUNCTIONS[code](transactions, config)
        for alert in produced:
            alert.rule_version = version
            if alert.dedupe_key in seen:
                continue
            seen.add(alert.dedupe_key)
            alerts.append(alert)
    alerts.sort(key=lambda a: (-SEVERITY_ORDER.get(a.severity, 0), a.rule_code))
    return alerts
