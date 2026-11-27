"""Django admin registrations.

Audit and investigation records are read-only in the admin as well as in the app.
"""

from django.contrib import admin

from core.models import (
    Alert,
    AlertTransaction,
    AuditLog,
    BankAccount,
    Customer,
    ImportBatch,
    InvestigationEvent,
    ModelRun,
    MonitoringRule,
    Profile,
    Transaction,
)


class ReadOnlyAdmin(admin.ModelAdmin):
    """Prevent creation, editing and deletion of append-only records."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Customer)
class CustomerAdmin(admin.ModelAdmin):
    list_display = ("customer_id", "customer_name", "kyc_status", "customer_risk_score")
    list_filter = ("kyc_status",)
    search_fields = ("customer_id", "customer_name", "email")


@admin.register(BankAccount)
class BankAccountAdmin(admin.ModelAdmin):
    list_display = ("account_id", "customer", "account_type", "account_status", "account_risk_score")
    list_filter = ("account_type", "account_status")
    search_fields = ("account_id", "customer__customer_id")


@admin.register(Transaction)
class TransactionAdmin(admin.ModelAdmin):
    list_display = (
        "transaction_id", "customer", "account", "transaction_timestamp",
        "transaction_direction", "amount", "device_id", "transaction_status", "is_anomalous",
    )
    list_filter = ("transaction_direction", "transaction_status", "is_anomalous")
    search_fields = ("transaction_id", "customer__customer_id", "account__account_id", "device_id")
    date_hierarchy = "transaction_timestamp"


@admin.register(MonitoringRule)
class MonitoringRuleAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "is_enabled", "version", "updated_at")


class AlertTransactionInline(admin.TabularInline):
    model = AlertTransaction
    extra = 0
    readonly_fields = ("transaction", "is_primary")


@admin.register(Alert)
class AlertAdmin(admin.ModelAdmin):
    list_display = ("id", "title", "source", "severity", "status", "customer", "created_at")
    list_filter = ("source", "severity", "status")
    search_fields = ("title", "dedupe_key", "customer__customer_id", "device_id")
    inlines = [AlertTransactionInline]


@admin.register(InvestigationEvent)
class InvestigationEventAdmin(ReadOnlyAdmin):
    list_display = ("alert", "action", "user", "from_status", "to_status", "created_at")


@admin.register(AuditLog)
class AuditLogAdmin(ReadOnlyAdmin):
    list_display = ("created_at", "user", "action", "entity_type", "entity_id")
    list_filter = ("action", "entity_type")
    search_fields = ("action", "entity_type", "entity_id")


@admin.register(ImportBatch)
class ImportBatchAdmin(admin.ModelAdmin):
    list_display = ("created_at", "kind", "file_name", "total_rows", "imported_rows",
                    "rejected_rows", "duplicate_rows", "status")
    list_filter = ("kind", "status")


@admin.register(ModelRun)
class ModelRunAdmin(admin.ModelAdmin):
    list_display = ("model_version", "trained_at", "threshold", "training_samples", "is_active")


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "role")
    list_filter = ("role",)
