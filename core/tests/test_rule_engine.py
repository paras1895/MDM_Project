"""Unit tests for the four monitoring rules (pure Python, no database)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from django.test import SimpleTestCase

from core.services.rule_engine import (
    DEFAULT_RULE_CONFIG,
    evaluate_r1,
    evaluate_r2,
    evaluate_r3,
    evaluate_r4,
    run_rules,
)

BASE = datetime(2026, 9, 5, 10, 0, 0, tzinfo=timezone.utc)


def make_txn(
    transaction_id,
    *,
    customer="C001",
    account="A1001",
    timestamp=None,
    direction="DEBIT",
    amount=100.0,
    status="SUCCESS",
    device="DEV-1",
    sender=None,
    receiver=None,
):
    sender_account = sender if sender is not None else (account if direction == "DEBIT" else "A9999")
    receiver_account = receiver if receiver is not None else (account if direction == "CREDIT" else "A8888")
    return {
        "transaction_id": transaction_id,
        "customer_id": customer,
        "account_id": account,
        "transaction_timestamp": timestamp or BASE,
        "transaction_type": "UPI",
        "transaction_direction": direction,
        "amount": amount,
        "sender_account": sender_account,
        "receiver_account": receiver_account,
        "device_id": device,
        "channel": "MOBILE",
        "transaction_status": status,
    }


class RuleR1Tests(SimpleTestCase):
    def setUp(self):
        self.customers = [
            {"customer_id": "C001", "customer_name": "Verified", "kyc_status": "VERIFIED"},
            {"customer_id": "C002", "customer_name": "Pending", "kyc_status": "PENDING"},
            {"customer_id": "C003", "customer_name": "Expired", "kyc_status": "EXPIRED"},
            {"customer_id": "C004", "customer_name": "Review", "kyc_status": "REVIEW_REQUIRED"},
        ]

    def test_verified_customer_does_not_trigger(self):
        alerts = evaluate_r1([make_txn("T1", customer="C001")], self.customers)
        self.assertEqual(alerts, [])

    def test_pending_expired_review_customers_trigger(self):
        transactions = [
            make_txn("T1", customer="C002"),
            make_txn("T2", customer="C003"),
            make_txn("T3", customer="C004"),
        ]
        alerts = evaluate_r1(transactions, self.customers)
        self.assertEqual(len(alerts), 3)
        self.assertEqual({a.rule_code for a in alerts}, {"R1"})
        by_customer = {a.customer_id: a for a in alerts}
        self.assertEqual(by_customer["C003"].severity, "HIGH")
        self.assertEqual(by_customer["C002"].severity, "MEDIUM")
        self.assertIn("KYC status is EXPIRED", by_customer["C003"].explanation)
        self.assertEqual(by_customer["C003"].evidence["kyc_status"], "EXPIRED")

    def test_failed_transaction_is_ignored(self):
        alerts = evaluate_r1([make_txn("T1", customer="C002", status="FAILED")], self.customers)
        self.assertEqual(alerts, [])

    def test_dedupe_key_is_stable(self):
        first = evaluate_r1([make_txn("T1", customer="C002")], self.customers)
        second = evaluate_r1([make_txn("T1", customer="C002")], self.customers)
        self.assertEqual(first[0].dedupe_key, second[0].dedupe_key)


class RuleR2Tests(SimpleTestCase):
    def _burst(self, count, spacing_seconds=10, start=BASE, customer="C001"):
        return [
            make_txn(
                f"T{i}",
                customer=customer,
                timestamp=start + timedelta(seconds=i * spacing_seconds),
                amount=1000.0,
            )
            for i in range(count)
        ]

    def test_ten_outgoing_transactions_do_not_trigger(self):
        self.assertEqual(evaluate_r2(self._burst(10)), [])

    def test_eleven_outgoing_transactions_trigger(self):
        alerts = evaluate_r2(self._burst(11))
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].evidence["transaction_count"], 11)
        self.assertEqual(alerts[0].threshold_snapshot["count_threshold"], 10)

    def test_transactions_outside_rolling_window_do_not_trigger(self):
        transactions = [
            make_txn(f"T{i}", timestamp=BASE + timedelta(minutes=i)) for i in range(11)
        ]
        # 10 minutes apart: never more than one transaction per five-minute window.
        self.assertEqual(evaluate_r2(transactions), [])

    def test_window_boundary_is_inclusive(self):
        transactions = [
            make_txn(f"T{i}", timestamp=BASE + timedelta(seconds=i * 30)) for i in range(11)
        ]
        # 10 transactions span 300 seconds; the 11th is exactly at +300s and is included.
        alerts = evaluate_r2(transactions)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].evidence["window_seconds"], 300)

    def test_failed_and_incoming_transactions_are_excluded(self):
        transactions = self._burst(9)
        transactions.append(make_txn("F1", timestamp=BASE + timedelta(seconds=5), status="FAILED"))
        transactions.append(
            make_txn("C1", timestamp=BASE + timedelta(seconds=6), direction="CREDIT")
        )
        self.assertEqual(evaluate_r2(transactions), [])

    def test_configured_comparison_can_be_inclusive(self):
        ten = self._burst(10)
        self.assertEqual(len(evaluate_r2(ten, {"comparison": ">="})), 1)
        self.assertEqual(evaluate_r2(ten, {"comparison": ">"}), [])

    def test_alert_links_every_supporting_transaction(self):
        alerts = evaluate_r2(self._burst(12))
        self.assertEqual(len(alerts[0].transaction_ids), 12)
        self.assertEqual(alerts[0].evidence["total_amount"], 12000.0)


class RuleR3Tests(SimpleTestCase):
    def _pair(self, incoming=25000.0, outgoing=20000.0, gap_minutes=10):
        return [
            make_txn("IN1", direction="CREDIT", amount=incoming, receiver="A1001",
                     timestamp=BASE, customer="C001"),
            make_txn("OUT1", direction="DEBIT", amount=outgoing, sender="A1001",
                     timestamp=BASE + timedelta(minutes=gap_minutes), customer="C001"),
        ]

    def test_incoming_below_threshold_is_not_eligible(self):
        self.assertEqual(evaluate_r3(self._pair(incoming=19999.99, outgoing=19999.99)), [])

    def test_incoming_at_threshold_is_eligible(self):
        alerts = evaluate_r3(self._pair(incoming=20000.0, outgoing=16000.0))
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].evidence["incoming_amount"], 20000.0)

    def test_79_percent_movement_does_not_trigger(self):
        self.assertEqual(evaluate_r3(self._pair(incoming=25000.0, outgoing=19750.0)), [])

    def test_exactly_80_percent_movement_triggers(self):
        alerts = evaluate_r3(self._pair(incoming=25000.0, outgoing=20000.0))
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].evidence["percentage_moved"], 80.0)

    def test_outgoing_after_the_window_does_not_trigger(self):
        self.assertEqual(evaluate_r3(self._pair(gap_minutes=31)), [])

    def test_outgoing_exactly_at_window_boundary_triggers(self):
        self.assertEqual(len(evaluate_r3(self._pair(gap_minutes=30))), 1)

    def test_failed_outgoing_transfers_are_ignored(self):
        transactions = self._pair()
        transactions[1]["transaction_status"] = "FAILED"
        self.assertEqual(evaluate_r3(transactions), [])

    def test_dedupe_key_is_per_incoming_transaction(self):
        alerts = evaluate_r3(self._pair())
        self.assertEqual(alerts[0].dedupe_key, "R3:A1001:IN1")
        repeat = evaluate_r3(self._pair())
        self.assertEqual(alerts[0].dedupe_key, repeat[0].dedupe_key)

    def test_multiple_outgoing_transactions_are_accumulated_deterministically(self):
        transactions = [
            make_txn("IN1", direction="CREDIT", amount=50000.0, receiver="A1001", timestamp=BASE),
            make_txn("O1", direction="DEBIT", amount=20000.0, sender="A1001",
                     timestamp=BASE + timedelta(minutes=1)),
            make_txn("O2", direction="DEBIT", amount=25000.0, sender="A1001",
                     timestamp=BASE + timedelta(minutes=2)),
            make_txn("O3", direction="DEBIT", amount=10000.0, sender="A1001",
                     timestamp=BASE + timedelta(minutes=3)),
        ]
        alerts = evaluate_r3(transactions)
        self.assertEqual(len(alerts), 1)
        # Smallest chronological prefix reaching 80% (40,000) is O1 + O2.
        self.assertEqual(alerts[0].evidence["outgoing_transaction_ids"], ["O1", "O2"])
        self.assertEqual(alerts[0].evidence["outgoing_amount"], 45000.0)


class RuleR4Tests(SimpleTestCase):
    def _device_transactions(self, offsets_hours, device="DEV-SHARED"):
        return [
            make_txn(
                f"T{i}",
                customer=f"C{i:03d}",
                account=f"A{1000 + i}",
                timestamp=BASE + timedelta(hours=offset),
                device=device,
            )
            for i, offset in enumerate(offsets_hours)
        ]

    def test_three_customers_do_not_trigger(self):
        self.assertEqual(evaluate_r4(self._device_transactions([0, 1, 2])), [])

    def test_four_customers_within_24_hours_trigger(self):
        alerts = evaluate_r4(self._device_transactions([0, 5, 10, 20]))
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].evidence["distinct_customer_count"], 4)
        self.assertEqual(alerts[0].device_id, "DEV-SHARED")

    def test_four_customers_outside_window_do_not_trigger(self):
        self.assertEqual(evaluate_r4(self._device_transactions([0, 9, 18, 27])), [])

    def test_boundary_at_24_hours_is_inclusive(self):
        alerts = evaluate_r4(self._device_transactions([0, 8, 16, 24]))
        self.assertEqual(len(alerts), 1)

    def test_repeated_customer_is_counted_once(self):
        transactions = self._device_transactions([0, 1, 2])
        transactions.append(make_txn("T4", customer="C000", account="A1000",
                                     timestamp=BASE + timedelta(hours=3), device="DEV-SHARED"))
        self.assertEqual(evaluate_r4(transactions), [])

    def test_alert_states_device_alone_is_not_suspicious(self):
        alerts = evaluate_r4(self._device_transactions([0, 1, 2, 3]))
        self.assertIn("not by itself suspicious", alerts[0].explanation.lower())


class RuleOrchestrationTests(SimpleTestCase):
    def test_disabled_rules_are_skipped(self):
        transactions = [make_txn("T1", customer="C002")]
        customers = [{"customer_id": "C002", "customer_name": "Pending", "kyc_status": "PENDING"}]
        enabled = run_rules(transactions, customers)
        self.assertEqual(len(enabled), 1)
        disabled = run_rules(
            transactions, customers, {"R1": {"enabled": False, "config": {}, "version": "1.0"}}
        )
        self.assertEqual(disabled, [])

    def test_default_r2_threshold_is_documented_as_greater_than(self):
        self.assertEqual(DEFAULT_RULE_CONFIG["R2"]["comparison"], ">")
        self.assertEqual(DEFAULT_RULE_CONFIG["R2"]["count_threshold"], 10)
        self.assertEqual(DEFAULT_RULE_CONFIG["R3"]["min_incoming_amount"], 20000.0)
        self.assertEqual(DEFAULT_RULE_CONFIG["R4"]["min_distinct_customers"], 4)

    def test_run_rules_returns_unique_dedupe_keys(self):
        customers = [{"customer_id": "C001", "customer_name": "A", "kyc_status": "PENDING"}]
        transactions = [make_txn("T1", customer="C001")]
        alerts = run_rules(transactions, customers)
        keys = [a.dedupe_key for a in alerts]
        self.assertEqual(len(keys), len(set(keys)))
