"""Application integration tests: authentication, roles, monitoring and investigation."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from django.contrib.auth import authenticate, get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone as dj_timezone

from core.services import demo_data
from core.models import (
    Alert,
    AuditLog,
    BankAccount,
    Customer,
    InvestigationEvent,
    MonitoringRule,
    Profile,
    Transaction,
)

BASE = datetime(2026, 9, 5, 10, 0, tzinfo=timezone.utc)


def create_user(username: str, role: str):
    user = get_user_model().objects.create_user(username=username, password="TestPass123!")
    Profile.objects.create(user=user, role=role)
    return user


def create_txn(transaction_id, customer, account, *, direction="DEBIT", amount="100.00",
               timestamp=None, status="SUCCESS", device="DEV-1"):
    sender = account if direction == "DEBIT" else "A9999"
    receiver = account if direction == "CREDIT" else "A8888"
    return Transaction.objects.create(
        transaction_id=transaction_id,
        account=account,
        customer=customer,
        transaction_timestamp=timestamp or BASE,
        transaction_type="UPI",
        transaction_direction=direction,
        amount=Decimal(amount),
        sender_account=sender,
        receiver_account=receiver,
        device_id=device,
        channel="MOBILE",
        transaction_status=status,
    )


class WorkflowTestCase(TestCase):
    def setUp(self):
        self.admin = create_user("admin_test", Profile.Role.ADMIN)
        self.officer = create_user("officer_test", Profile.Role.OFFICER)
        self.auditor = create_user("auditor_test", Profile.Role.AUDITOR)

        self.verified = Customer.objects.create(
            customer_id="C001", customer_name="Verified Customer", kyc_status="VERIFIED",
            customer_risk_score=20,
        )
        self.expired = Customer.objects.create(
            customer_id="C002", customer_name="Expired KYC Customer", kyc_status="EXPIRED",
            customer_risk_score=70,
        )
        self.account_one = BankAccount.objects.create(
            account_id="A1001", customer=self.verified, account_type="SAVINGS",
            account_status="ACTIVE", account_risk_score=20,
        )
        self.account_two = BankAccount.objects.create(
            account_id="A1002", customer=self.expired, account_type="SAVINGS",
            account_status="ACTIVE", account_risk_score=70,
        )

        create_txn("TXN1", self.expired, self.account_two, amount="500.00")
        create_txn("TXN2", self.verified, self.account_one, direction="CREDIT",
                   amount="25000.00", timestamp=BASE)
        create_txn("TXN3", self.verified, self.account_one, amount="20000.00",
                   timestamp=BASE + timedelta(minutes=5))
        create_txn("TXN4", self.verified, self.account_one, amount="900.00",
                   status="FAILED", timestamp=BASE + timedelta(minutes=6))

    # -- authentication & roles ------------------------------------------
    def test_anonymous_user_is_redirected_to_login(self):
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response["Location"])

    def test_login_and_dashboard(self):
        response = self.client.post(
            reverse("login"), {"username": "officer_test", "password": "TestPass123!"}, follow=True
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Compliance dashboard")
        self.assertContains(response, "Bank accounts")
        self.assertEqual(response.context["stats"]["customers"], 2)

    def test_auditor_is_read_only_and_cannot_see_imports(self):
        self.client.force_login(self.auditor)
        self.assertEqual(self.client.get(reverse("alerts")).status_code, 200)
        self.assertEqual(self.client.get(reverse("audit_logs")).status_code, 200)
        self.assertEqual(self.client.get(reverse("import_data")).status_code, 403)
        self.assertEqual(self.client.get(reverse("customer_create")).status_code, 403)

    def test_officer_cannot_view_audit_history_or_imports(self):
        self.client.force_login(self.officer)
        self.assertEqual(self.client.get(reverse("audit_logs")).status_code, 403)
        self.assertEqual(self.client.get(reverse("import_data")).status_code, 403)
        self.assertEqual(self.client.get(reverse("customer_create")).status_code, 403)

    def test_admin_can_access_administration_pages(self):
        self.client.force_login(self.admin)
        for name in ["import_data", "customer_create", "audit_logs", "monitoring_rules",
                     "ml_dashboard", "reports"]:
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)

    # -- customers --------------------------------------------------------
    def test_admin_can_create_customer_and_audit_event_is_written(self):
        self.client.force_login(self.admin)
        response = self.client.post(
            reverse("customer_create"),
            {
                "customer_id": "C900", "customer_name": "New Customer", "age": 30,
                "email": "new@example.com", "customer_since": "2024-01-01",
                "kyc_status": "VERIFIED", "kyc_last_verified": "2026-01-01",
                "customer_risk_score": 15,
            },
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(Customer.objects.filter(pk="C900").exists())
        self.assertTrue(AuditLog.objects.filter(action="CUSTOMER_CREATED", entity_id="C900").exists())

    def test_customer_search_and_filters(self):
        self.client.force_login(self.officer)
        response = self.client.get(reverse("customers"), {"kyc": "EXPIRED"})
        self.assertContains(response, "C002")
        self.assertNotContains(response, "C001")
        response = self.client.get(reverse("customers"), {"q": "Verified"})
        self.assertContains(response, "C001")

    def test_customer_detail_shows_accounts_and_transactions(self):
        self.client.force_login(self.officer)
        response = self.client.get(reverse("customer_detail", args=["C001"]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "A1001")
        self.assertContains(response, "TXN2")

    # -- monitoring -------------------------------------------------------
    def test_monitoring_creates_rule_alerts_and_is_idempotent(self):
        self.client.force_login(self.admin)
        self.client.post(reverse("monitoring_run"), follow=True)
        self.assertTrue(Alert.objects.filter(rule__code="R1").exists())
        self.assertTrue(Alert.objects.filter(rule__code="R3").exists())
        r1 = Alert.objects.get(rule__code="R1")
        self.assertEqual(r1.status, Alert.Status.NEW)
        self.assertEqual(r1.customer_id, "C002")
        self.assertEqual(list(r1.transactions.values_list("transaction_id", flat=True)), ["TXN1"])
        self.assertIn("KYC status is EXPIRED", r1.explanation)
        self.assertEqual(r1.rule_version, "1.0")

        count_before = Alert.objects.count()
        self.client.post(reverse("monitoring_run"), follow=True)
        self.assertEqual(Alert.objects.count(), count_before)
        self.assertTrue(MonitoringRule.objects.filter(code="R2").exists())

    def test_failed_transactions_do_not_create_alerts(self):
        self.client.force_login(self.admin)
        self.client.post(reverse("monitoring_run"), follow=True)
        # The failed transaction must never be part of an alert's evidence.
        self.assertFalse(
            Alert.objects.filter(transactions__transaction_id="TXN4").exists()
        )
        # The incoming credit of the R3 scenario is legitimate evidence for that alert,
        # but it must not itself trigger an R1 alert for the verified customer.
        self.assertFalse(
            Alert.objects.filter(rule__code="R1", transactions__transaction_id="TXN2").exists()
        )
        r3 = Alert.objects.get(rule__code="R3")
        self.assertEqual(
            set(r3.transactions.values_list("transaction_id", flat=True)), {"TXN2", "TXN3"}
        )

    def test_monitoring_requires_admin_role(self):
        self.client.force_login(self.officer)
        response = self.client.post(reverse("monitoring_run"))
        self.assertEqual(response.status_code, 403)

    # -- investigation ----------------------------------------------------
    def _create_alerts(self):
        self.client.force_login(self.admin)
        self.client.post(reverse("monitoring_run"), follow=True)
        return Alert.objects.get(rule__code="R1")

    def test_alert_detail_displays_evidence(self):
        alert = self._create_alerts()
        response = self.client.get(reverse("alert_detail", args=[alert.pk]))
        self.assertContains(response, "Why this alert was raised")
        self.assertContains(response, "TXN1")
        self.assertContains(response, "Configured thresholds")
        self.assertContains(response, "Expired KYC Customer")

    def test_note_assignment_and_closure_flow(self):
        alert = self._create_alerts()
        self.client.force_login(self.officer)

        self.client.post(
            reverse("alert_action", args=[alert.pk]),
            {"action": "note", "notes": "Requested fresh KYC documents."},
            follow=True,
        )
        self.assertTrue(
            InvestigationEvent.objects.filter(alert=alert, action="NOTE").exists()
        )

        self.client.post(
            reverse("alert_action", args=[alert.pk]), {"action": "assign"}, follow=True
        )
        alert.refresh_from_db()
        self.assertEqual(alert.assigned_to, self.officer)

        self.client.post(
            reverse("alert_action", args=[alert.pk]),
            {"action": "status", "status": "UNDER_REVIEW", "notes": "Reviewing KYC documents."},
            follow=True,
        )
        alert.refresh_from_db()
        self.assertEqual(alert.status, Alert.Status.UNDER_REVIEW)

        # Closing without a decision is rejected by the form.
        self.client.post(
            reverse("alert_action", args=[alert.pk]),
            {"action": "status", "status": "CLOSED"},
            follow=True,
        )
        alert.refresh_from_db()
        self.assertEqual(alert.status, Alert.Status.UNDER_REVIEW)

        self.client.post(
            reverse("alert_action", args=[alert.pk]),
            {"action": "status", "status": "CLOSED",
             "decision": "No further action; KYC renewed after review."},
            follow=True,
        )
        alert.refresh_from_db()
        self.assertEqual(alert.status, Alert.Status.CLOSED)
        self.assertIsNotNone(alert.closed_at)
        self.assertIn("KYC renewed", alert.decision)
        self.assertTrue(
            InvestigationEvent.objects.filter(alert=alert, action="DECISION").exists()
        )
        self.assertTrue(
            AuditLog.objects.filter(action="ALERT_STATUS_CHANGED", entity_id=str(alert.pk)).exists()
        )
        self.assertTrue(
            AuditLog.objects.filter(action="ALERT_DECISION_RECORDED", entity_id=str(alert.pk)).exists()
        )

    def test_invalid_status_transition_is_rejected(self):
        alert = self._create_alerts()
        self.client.force_login(self.officer)
        self.client.post(
            reverse("alert_action", args=[alert.pk]),
            {"action": "status", "status": "CLOSED", "decision": "Close immediately."},
            follow=True,
        )
        alert.refresh_from_db()
        self.assertEqual(alert.status, Alert.Status.NEW)

    def test_auditor_cannot_change_alert_status(self):
        alert = self._create_alerts()
        self.client.force_login(self.auditor)
        response = self.client.post(
            reverse("alert_action", args=[alert.pk]),
            {"action": "status", "status": "UNDER_REVIEW"},
        )
        self.assertEqual(response.status_code, 403)
        alert.refresh_from_db()
        self.assertEqual(alert.status, Alert.Status.NEW)

    # -- rules ------------------------------------------------------------
    def test_rule_configuration_is_validated_and_audited(self):
        self.client.force_login(self.admin)
        self.client.get(reverse("monitoring_rules"))
        rule = MonitoringRule.objects.get(code="R2")

        self.client.post(
            reverse("rule_edit", args=["R2"]),
            {"count_threshold": 5, "window_minutes": 5, "is_enabled": "on", "note": "Tighten burst rule"},
            follow=True,
        )
        rule.refresh_from_db()
        self.assertEqual(rule.config["count_threshold"], 5)
        self.assertTrue(rule.is_enabled)
        self.assertTrue(
            AuditLog.objects.filter(action="RULE_UPDATED", entity_id="R2").exists()
        )

        self.client.post(
            reverse("rule_edit", args=["R2"]),
            {"count_threshold": 0, "window_minutes": 5, "is_enabled": "on"},
            follow=True,
        )
        rule.refresh_from_db()
        self.assertEqual(rule.config["count_threshold"], 5)

    def test_non_admin_cannot_edit_rules(self):
        self.client.force_login(self.officer)
        response = self.client.post(
            reverse("rule_edit", args=["R2"]),
            {"count_threshold": 3, "window_minutes": 5, "is_enabled": "on"},
        )
        self.assertEqual(response.status_code, 403)

    # -- reports & audit --------------------------------------------------
    def test_reports_and_exports(self):
        self._create_alerts()
        self.client.force_login(self.officer)
        response = self.client.get(reverse("reports"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Transactions monitored")

        export = self.client.get(reverse("report_export", args=["alerts"]))
        self.assertEqual(export.status_code, 200)
        self.assertEqual(export["Content-Type"], "text/csv")
        self.assertIn("alert_id", export.content.decode().splitlines()[0])

        summary = self.client.get(reverse("report_export", args=["summary"]))
        self.assertEqual(summary.status_code, 200)

    def test_audit_log_is_append_only(self):
        entry = AuditLog.objects.create(action="TEST_EVENT", entity_type="Test")
        entry.action = "CHANGED"
        with self.assertRaises(ValueError):
            entry.save()
        with self.assertRaises(ValueError):
            entry.delete()

    def test_audit_history_filters(self):
        AuditLog.objects.create(action="ALERT_CLOSED", entity_type="Alert", entity_id="1")
        self.client.force_login(self.auditor)
        response = self.client.get(reverse("audit_logs"), {"action": "ALERT_CLOSED"})
        self.assertContains(response, "ALERT_CLOSED")
        response = self.client.get(reverse("audit_logs"), {"action": "NOTHING"})
        self.assertContains(response, "No audit entries match")

    # -- imports ----------------------------------------------------------
    def test_admin_can_download_template(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse("download_template", args=["transaction"]))
        self.assertEqual(response.status_code, 200)
        self.assertIn("transaction_id", response.content.decode())

    def test_csv_upload_through_view(self):
        self.client.force_login(self.admin)
        content = (
            "customer_id,customer_name,age,email,customer_since,kyc_status,"
            "kyc_last_verified,customer_risk_score\n"
            "C950,Uploaded Customer,29,uploaded@example.com,2023-02-01,VERIFIED,2025-12-01,12\n"
        )
        upload = SimpleUploadedFile("customers.csv", content.encode(), content_type="text/csv")
        response = self.client.post(
            reverse("import_data"), {"kind": "customer", "file": upload}, follow=True
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(Customer.objects.filter(pk="C950").exists())

    # -- dashboard & ML pages --------------------------------------------
    def test_dashboard_metrics_reflect_database(self):
        self._create_alerts()
        response = self.client.get(reverse("dashboard"))
        self.assertContains(response, "Total alerts")
        self.assertGreaterEqual(Alert.objects.count(), 2)
        self.assertContains(response, str(Customer.objects.count()))

    def test_ml_dashboard_is_available(self):
        self.client.force_login(self.officer)
        response = self.client.get(reverse("ml_dashboard"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Machine learning")


class DemoUserPasswordTests(TestCase):
    @override_settings(PAYGUARD_DEMO_PASSWORD="DemoPass@123")
    def test_demo_passwords_are_reset_to_the_configured_value(self):
        info = demo_data.reset_demo_passwords()
        self.assertEqual(len(info["users"]), 3)
        for username in ["admin", "officer", "auditor"]:
            self.assertTrue(
                authenticate(username=username, password="DemoPass@123"),
                f"{username} should authenticate with the configured demo password",
            )
        self.assertEqual(
            Profile.objects.get(user__username="officer").role, Profile.Role.OFFICER
        )
        self.assertTrue(AuditLog.objects.filter(action="DEMO_PASSWORDS_RESET").exists())
