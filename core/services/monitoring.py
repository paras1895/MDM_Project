"""Monitoring orchestration: run the rules, persist explainable alerts, score ML."""

from __future__ import annotations

import logging
from collections import Counter

from django.db import transaction as db_transaction
from django.utils import timezone

from core.models import Alert, AlertTransaction, BankAccount, Customer, MonitoringRule, Transaction
from core.services import audit_service, ml_service
from core.services.rule_engine import (
    DEFAULT_RULE_CONFIG,
    RULE_METADATA,
    AlertCandidate,
    run_rules,
)

logger = logging.getLogger("payguard.monitoring")


def ensure_default_rules() -> list[MonitoringRule]:
    """Create the four default rules if they do not exist yet."""
    rules = []
    for code, meta in RULE_METADATA.items():
        rule, _ = MonitoringRule.objects.get_or_create(
            code=code,
            defaults={
                "name": meta["name"],
                "description": meta["description"],
                "is_enabled": True,
                "config": DEFAULT_RULE_CONFIG[code],
                "version": meta["version"],
            },
        )
        rules.append(rule)
    return rules


def _rule_configs(rules: list[MonitoringRule]) -> dict[str, dict]:
    return {
        rule.code: {
            "enabled": rule.is_enabled,
            "config": rule.config or {},
            "version": rule.version,
        }
        for rule in rules
    }


def _persist_candidates(
    candidates: list[AlertCandidate], rules_by_code: dict[str, MonitoringRule]
) -> tuple[int, int, Counter]:
    """Persist candidates idempotently. Returns (created, skipped, per_rule)."""
    created = 0
    skipped = 0
    per_rule: Counter = Counter()

    existing_keys = set(
        Alert.objects.filter(dedupe_key__in=[c.dedupe_key for c in candidates])
        .values_list("dedupe_key", flat=True)
    )

    for candidate in candidates:
        if candidate.dedupe_key in existing_keys:
            skipped += 1
            continue
        transactions = list(
            Transaction.objects.filter(transaction_id__in=candidate.transaction_ids)
        )
        customer = None
        account = None
        if transactions:
            first = transactions[0]
            account = first.account
            customer = first.customer
        elif candidate.account_id:
            account = BankAccount.objects.filter(account_id=candidate.account_id).first()
            customer = account.customer if account else None

        with db_transaction.atomic():
            alert = Alert.objects.create(
                source=Alert.Source.RULE,
                rule=rules_by_code.get(candidate.rule_code),
                customer=customer,
                account=account,
                device_id=candidate.device_id,
                severity=candidate.severity,
                status=Alert.Status.NEW,
                title=candidate.title,
                explanation=candidate.explanation,
                evidence=candidate.evidence,
                threshold_snapshot=candidate.threshold_snapshot,
                rule_version=candidate.rule_version,
                dedupe_key=candidate.dedupe_key,
            )
            AlertTransaction.objects.bulk_create(
                [
                    AlertTransaction(
                        alert=alert,
                        transaction=txn,
                        is_primary=(index == 0),
                    )
                    for index, txn in enumerate(transactions)
                ],
                ignore_conflicts=True,
            )
        created += 1
        per_rule[candidate.rule_code] += 1
    return created, skipped, per_rule


def run_monitoring(*, user=None, score_ml: bool = True) -> dict:
    """Execute all enabled rules and the ML scorer over the stored transactions."""
    rules = ensure_default_rules()
    rules_by_code = {rule.code: rule for rule in rules}
    started = timezone.now()

    transaction_rows = list(
        Transaction.objects.filter(transaction_status=Transaction.Status.SUCCESS).values(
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
        )
    )
    customer_rows = list(
        Customer.objects.values("customer_id", "customer_name", "kyc_status")
    )

    candidates = run_rules(transaction_rows, customer_rows, _rule_configs(rules))
    created, skipped, per_rule = _persist_candidates(candidates, rules_by_code)

    ml_summary = (
        ml_service.score_and_alert()
        if score_ml
        else {"available": ml_service.model_available(), "skipped": True}
    )

    duration = (timezone.now() - started).total_seconds()
    summary = {
        "transactions_evaluated": len(transaction_rows),
        "rule_candidates": len(candidates),
        "alerts_created": created,
        "alerts_skipped_existing": skipped,
        "alerts_by_rule": dict(per_rule),
        "ml": ml_summary,
        "duration_seconds": round(duration, 2),
    }
    audit_service.log(
        user=user,
        action="MONITORING_RUN",
        entity_type="MonitoringRun",
        entity_id=started.isoformat(),
        details=summary,
    )
    logger.info("Monitoring run completed: %s", summary)
    return summary
