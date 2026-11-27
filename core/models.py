"""PayGuard database models.

Design notes
------------
* Business identifiers (customer/account/transaction ids) are natural primary keys
  because they come from the uploaded dataset and must stay traceable.
* Alerts reference their supporting transactions through ``AlertTransaction``.
* ``InvestigationEvent`` and ``AuditLog`` are append-only: the application never
  updates or deletes them.
* The database is intentionally simple and PostgreSQL compatible (JSONField, no
  SQLite-specific features are used).
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.utils import timezone


class Customer(models.Model):
    class KYCStatus(models.TextChoices):
        VERIFIED = "VERIFIED", "Verified"
        PENDING = "PENDING", "Pending"
        EXPIRED = "EXPIRED", "Expired"
        REVIEW_REQUIRED = "REVIEW_REQUIRED", "Review required"

    customer_id = models.CharField(max_length=20, primary_key=True)
    customer_name = models.CharField(max_length=120)
    age = models.PositiveSmallIntegerField(null=True, blank=True)
    email = models.EmailField(blank=True)
    customer_since = models.DateField(null=True, blank=True)
    kyc_status = models.CharField(
        max_length=20, choices=KYCStatus.choices, default=KYCStatus.VERIFIED, db_index=True
    )
    kyc_last_verified = models.DateField(null=True, blank=True)
    customer_risk_score = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["customer_id"]
        verbose_name = "Customer"
        verbose_name_plural = "Customers"

    def __str__(self) -> str:
        return f"{self.customer_id} - {self.customer_name}"

    @property
    def has_verification_gap(self) -> bool:
        return self.kyc_status != self.KYCStatus.VERIFIED

    @property
    def risk_band(self) -> str:
        if self.customer_risk_score >= 70:
            return "High"
        if self.customer_risk_score >= 40:
            return "Medium"
        return "Low"


class BankAccount(models.Model):
    class AccountType(models.TextChoices):
        SAVINGS = "SAVINGS", "Savings"
        CURRENT = "CURRENT", "Current"
        SALARY = "SALARY", "Salary"

    class AccountStatus(models.TextChoices):
        ACTIVE = "ACTIVE", "Active"
        DORMANT = "DORMANT", "Dormant"
        FROZEN = "FROZEN", "Frozen"

    account_id = models.CharField(max_length=20, primary_key=True)
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="accounts")
    account_type = models.CharField(max_length=20, choices=AccountType.choices)
    account_status = models.CharField(
        max_length=20, choices=AccountStatus.choices, default=AccountStatus.ACTIVE
    )
    account_risk_score = models.PositiveSmallIntegerField(default=0)
    currency = models.CharField(max_length=3, default="INR")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["account_id"]

    def __str__(self) -> str:
        return f"{self.account_id} ({self.customer_id})"


class Transaction(models.Model):
    class Direction(models.TextChoices):
        DEBIT = "DEBIT", "Debit"
        CREDIT = "CREDIT", "Credit"

    class Status(models.TextChoices):
        SUCCESS = "SUCCESS", "Success"
        FAILED = "FAILED", "Failed"
        REVERSED = "REVERSED", "Reversed"

    transaction_id = models.CharField(max_length=24, primary_key=True)
    account = models.ForeignKey(BankAccount, on_delete=models.CASCADE, related_name="transactions")
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="transactions")
    transaction_timestamp = models.DateTimeField(db_index=True)
    transaction_type = models.CharField(max_length=20)
    transaction_direction = models.CharField(max_length=10, choices=Direction.choices)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    sender_account = models.CharField(max_length=20, blank=True)
    receiver_account = models.CharField(max_length=20, blank=True)
    device_id = models.CharField(max_length=40, blank=True, db_index=True)
    channel = models.CharField(max_length=20, blank=True)
    transaction_status = models.CharField(
        max_length=12, choices=Status.choices, default=Status.SUCCESS, db_index=True
    )
    anomaly_score = models.FloatField(null=True, blank=True)
    is_anomalous = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-transaction_timestamp"]
        indexes = [
            models.Index(fields=["customer", "transaction_timestamp"]),
            models.Index(fields=["account", "transaction_timestamp"]),
            models.Index(fields=["transaction_status", "transaction_direction"]),
        ]

    def __str__(self) -> str:
        return f"{self.transaction_id} ({self.transaction_direction} {self.amount})"


class MonitoringRule(models.Model):
    code = models.CharField(max_length=10, unique=True)
    name = models.CharField(max_length=120)
    description = models.TextField()
    is_enabled = models.BooleanField(default=True)
    config = models.JSONField(default=dict)
    version = models.CharField(max_length=10, default="1.0")
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="updated_rules",
    )

    class Meta:
        ordering = ["code"]

    def __str__(self) -> str:
        return f"{self.code} - {self.name}"


class Alert(models.Model):
    class Source(models.TextChoices):
        RULE = "RULE", "Monitoring rule"
        ML = "ML", "Isolation Forest"

    class Severity(models.TextChoices):
        HIGH = "HIGH", "High"
        MEDIUM = "MEDIUM", "Medium"
        LOW = "LOW", "Low"

    class Status(models.TextChoices):
        NEW = "NEW", "New"
        UNDER_REVIEW = "UNDER_REVIEW", "Under review"
        ESCALATED = "ESCALATED", "Escalated"
        CLOSED = "CLOSED", "Closed"

    source = models.CharField(max_length=8, choices=Source.choices, default=Source.RULE)
    rule = models.ForeignKey(
        MonitoringRule, null=True, blank=True, on_delete=models.SET_NULL, related_name="alerts"
    )
    customer = models.ForeignKey(
        Customer, null=True, blank=True, on_delete=models.SET_NULL, related_name="alerts"
    )
    account = models.ForeignKey(
        BankAccount, null=True, blank=True, on_delete=models.SET_NULL, related_name="alerts"
    )
    device_id = models.CharField(max_length=40, blank=True)
    severity = models.CharField(max_length=10, choices=Severity.choices, db_index=True)
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.NEW, db_index=True
    )
    title = models.CharField(max_length=255)
    explanation = models.TextField()
    evidence = models.JSONField(default=dict)
    threshold_snapshot = models.JSONField(default=dict)
    rule_version = models.CharField(max_length=10, blank=True)
    anomaly_score = models.FloatField(null=True, blank=True)
    dedupe_key = models.CharField(max_length=255, unique=True)
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="assigned_alerts",
    )
    decision = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    transactions = models.ManyToManyField(
        Transaction, through="AlertTransaction", related_name="alerts"
    )

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["status", "severity"]),
            models.Index(fields=["source", "created_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.pk}: {self.title}"

    @property
    def is_open(self) -> bool:
        return self.status != self.Status.CLOSED

    def close(self) -> None:
        self.status = self.Status.CLOSED
        self.closed_at = timezone.now()


class AlertTransaction(models.Model):
    alert = models.ForeignKey(Alert, on_delete=models.CASCADE, related_name="alert_transactions")
    transaction = models.ForeignKey(
        Transaction, on_delete=models.CASCADE, related_name="alert_links"
    )
    is_primary = models.BooleanField(default=False)

    class Meta:
        unique_together = [("alert", "transaction")]
        ordering = ["transaction__transaction_timestamp"]

    def __str__(self) -> str:
        return f"{self.alert_id} -> {self.transaction_id}"


class InvestigationEvent(models.Model):
    class Action(models.TextChoices):
        NOTE = "NOTE", "Investigation note"
        ASSIGN = "ASSIGN", "Case assigned"
        STATUS_CHANGE = "STATUS_CHANGE", "Status changed"
        DECISION = "DECISION", "Decision recorded"

    alert = models.ForeignKey(Alert, on_delete=models.CASCADE, related_name="events")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL
    )
    action = models.CharField(max_length=20, choices=Action.choices)
    notes = models.TextField(blank=True)
    from_status = models.CharField(max_length=20, blank=True)
    to_status = models.CharField(max_length=20, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.alert_id} {self.action}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValueError("Investigation events are append-only.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Investigation events are append-only.")


class AuditLog(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="audit_logs",
    )
    action = models.CharField(max_length=100)
    entity_type = models.CharField(max_length=50, blank=True)
    entity_id = models.CharField(max_length=64, blank=True)
    details = models.JSONField(default=dict, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Audit log"
        verbose_name_plural = "Audit logs"

    def __str__(self) -> str:
        return f"{self.created_at:%Y-%m-%d %H:%M} {self.action}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValueError("Audit log entries are append-only.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Audit log entries are append-only.")


class ImportBatch(models.Model):
    class Kind(models.TextChoices):
        CUSTOMER = "CUSTOMER", "Customers"
        ACCOUNT = "ACCOUNT", "Accounts"
        TRANSACTION = "TRANSACTION", "Transactions"

    class Status(models.TextChoices):
        COMPLETED = "COMPLETED", "Completed"
        PARTIAL = "PARTIAL", "Partially imported"
        FAILED = "FAILED", "Failed"

    kind = models.CharField(max_length=20, choices=Kind.choices)
    file_name = models.CharField(max_length=255)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL
    )
    total_rows = models.PositiveIntegerField(default=0)
    imported_rows = models.PositiveIntegerField(default=0)
    rejected_rows = models.PositiveIntegerField(default=0)
    duplicate_rows = models.PositiveIntegerField(default=0)
    errors = models.JSONField(default=list, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.COMPLETED)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.kind} import {self.created_at:%Y-%m-%d %H:%M} ({self.imported_rows} rows)"


class ModelRun(models.Model):
    trained_at = models.DateTimeField(default=timezone.now, db_index=True)
    model_version = models.CharField(max_length=80)
    dataset_fingerprint = models.CharField(max_length=64, blank=True)
    training_samples = models.PositiveIntegerField(default=0)
    features = models.JSONField(default=list)
    params = models.JSONField(default=dict)
    threshold = models.FloatField(default=0.0)
    metrics = models.JSONField(default=dict)
    artifact_path = models.CharField(max_length=255, blank=True)
    sklearn_version = models.CharField(max_length=20, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["-trained_at"]

    def __str__(self) -> str:
        return f"{self.model_version} ({self.trained_at:%Y-%m-%d %H:%M})"


class Profile(models.Model):
    class Role(models.TextChoices):
        ADMIN = "ADMIN", "Administrator"
        OFFICER = "OFFICER", "Compliance officer"
        AUDITOR = "AUDITOR", "Auditor"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile"
    )
    role = models.CharField(max_length=10, choices=Role.choices, default=Role.OFFICER)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"{self.user.username} ({self.role})"
