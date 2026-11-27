"""PayGuard views.

Every protected view is server-side authorised.  Templates only hide controls as
a convenience; the role decorators below are the real access control.
"""

from __future__ import annotations

import csv
import json
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView, LogoutView
from django.core.paginator import Paginator
from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncDate
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import urlencode
from django.views.decorators.http import require_POST

from core.forms import CustomerForm, ImportForm, InvestigationForm, PayGuardLoginForm, RuleConfigForm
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
    Transaction,
)
from core.permissions import (
    ROLE_ADMIN,
    admin_required,
    audit_viewer_required,
    can_investigate,
    get_role,
    investigator_required,
)
from core.services import audit_service, import_service, ml_service
from core.services.monitoring import ensure_default_rules, run_monitoring


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _querystring(request) -> str:
    params = request.GET.copy()
    params.pop("page", None)
    return urlencode({k: v for k, v in params.items() if v != ""})


def _paginate(request, queryset, per_page: int):
    paginator = Paginator(queryset, per_page)
    page_obj = paginator.get_page(request.GET.get("page"))
    return page_obj, _querystring(request)


def _alerts_queryset():
    return Alert.objects.select_related("rule", "customer", "account", "assigned_to")


def _trend(days: int = 14):
    """Return (labels, alert_counts, transaction_counts) for the last N days."""
    today = timezone.localdate()
    start = today - timedelta(days=days - 1)
    labels = [(start + timedelta(days=i)).isoformat() for i in range(days)]

    alert_rows = (
        Alert.objects.filter(created_at__date__gte=start)
        .annotate(day=TruncDate("created_at"))
        .values("day")
        .annotate(count=Count("id"))
    )
    alert_map = {row["day"].isoformat(): row["count"] for row in alert_rows}

    txn_rows = (
        Transaction.objects.filter(transaction_timestamp__date__gte=start)
        .annotate(day=TruncDate("transaction_timestamp"))
        .values("day")
        .annotate(count=Count("transaction_id"))
    )
    txn_map = {row["day"].isoformat(): row["count"] for row in txn_rows}

    return labels, [alert_map.get(label, 0) for label in labels], [txn_map.get(label, 0) for label in labels]


class PayGuardLoginView(LoginView):
    template_name = "login.html"
    authentication_form = PayGuardLoginForm
    redirect_authenticated_user = True


class PayGuardLogoutView(LogoutView):
    next_page = "login"


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------
@login_required
def dashboard(request):
    alerts = Alert.objects.all()
    stats = {
        "customers": Customer.objects.count(),
        "accounts": BankAccount.objects.count(),
        "transactions": Transaction.objects.count(),
        "alerts": alerts.count(),
        "pending": alerts.exclude(status=Alert.Status.CLOSED).count(),
        "closed": alerts.filter(status=Alert.Status.CLOSED).count(),
        "high_priority": alerts.filter(severity=Alert.Severity.HIGH)
        .exclude(status=Alert.Status.CLOSED)
        .count(),
        "escalated": alerts.filter(status=Alert.Status.ESCALATED).count(),
        "ml_alerts": alerts.filter(source=Alert.Source.ML).count(),
        "flagged_transactions": Transaction.objects.filter(is_anomalous=True).count(),
    }

    rule_rows = alerts.values("rule__code").annotate(count=Count("id")).order_by("rule__code")
    rule_labels = []
    rule_values = []
    for row in rule_rows:
        rule_labels.append(row["rule__code"] or "ML")
        rule_values.append(row["count"])

    status_rows = {row["status"]: row["count"] for row in alerts.values("status").annotate(count=Count("id"))}
    status_labels = [choice.label for choice in Alert.Status]
    status_values = [status_rows.get(choice.value, 0) for choice in Alert.Status]

    severity_rows = {
        row["severity"]: row["count"] for row in alerts.values("severity").annotate(count=Count("id"))
    }
    severity_labels = [choice.label for choice in Alert.Severity]
    severity_values = [severity_rows.get(choice.value, 0) for choice in Alert.Severity]

    trend_labels, trend_alerts, trend_transactions = _trend(14)

    context = {
        "stats": stats,
        "recent_alerts": _alerts_queryset().order_by("-created_at")[:8],
        "recent_activity": AuditLog.objects.select_related("user").order_by("-created_at")[:8],
        "rule_labels": rule_labels,
        "rule_values": rule_values,
        "status_labels": status_labels,
        "status_values": status_values,
        "severity_labels": severity_labels,
        "severity_values": severity_values,
        "trend_labels": trend_labels,
        "trend_alerts": trend_alerts,
        "trend_transactions": trend_transactions,
        "chart_data": {
            "trend": {
                "labels": [label[5:] for label in trend_labels],
                "alerts": trend_alerts,
                "transactions": trend_transactions,
            },
            "rules": {"labels": rule_labels, "values": rule_values},
            "status": {"labels": status_labels, "values": status_values},
            "severity": {"labels": severity_labels, "values": severity_values},
        },
        "active_page": "dashboard",
    }
    return render(request, "dashboard.html", context)


# ---------------------------------------------------------------------------
# Customers
# ---------------------------------------------------------------------------
@login_required
def customers(request):
    queryset = Customer.objects.annotate(
        accounts_count=Count("accounts", distinct=True),
        alerts_count=Count("alerts", distinct=True),
    )
    q = request.GET.get("q", "").strip()
    kyc = request.GET.get("kyc", "").strip()
    risk = request.GET.get("risk", "").strip()
    if q:
        queryset = queryset.filter(
            Q(customer_id__icontains=q) | Q(customer_name__icontains=q) | Q(email__icontains=q)
        )
    if kyc:
        queryset = queryset.filter(kyc_status=kyc)
    if risk == "high":
        queryset = queryset.filter(customer_risk_score__gte=70)
    elif risk == "medium":
        queryset = queryset.filter(customer_risk_score__gte=40, customer_risk_score__lt=70)
    elif risk == "low":
        queryset = queryset.filter(customer_risk_score__lt=40)

    page_obj, querystring = _paginate(request, queryset, 25)
    context = {
        "page_obj": page_obj,
        "querystring": querystring,
        "total": queryset.count(),
        "q": q,
        "kyc": kyc,
        "risk": risk,
        "kyc_choices": Customer.KYCStatus.choices,
        "active_page": "customers",
    }
    return render(request, "customers.html", context)


@login_required
def customer_detail(request, customer_id: str):
    customer = get_object_or_404(Customer, pk=customer_id)
    accounts = customer.accounts.all()
    transactions = customer.transactions.select_related("account").order_by("-transaction_timestamp")[:25]
    alerts = _alerts_queryset().filter(customer=customer).order_by("-created_at")[:15]
    aggregate = customer.transactions.aggregate(total=Sum("amount"), count=Count("transaction_id"))
    context = {
        "customer": customer,
        "accounts": accounts,
        "transactions": transactions,
        "alerts": alerts,
        "total_amount": aggregate["total"] or 0,
        "transaction_count": aggregate["count"],
        "active_page": "customers",
    }
    return render(request, "customer_detail.html", context)


@admin_required
def customer_create(request):
    if request.method == "POST":
        form = CustomerForm(request.POST)
        if form.is_valid():
            customer = form.save()
            audit_service.log(
                user=request.user, action="CUSTOMER_CREATED", entity_type="Customer",
                entity_id=customer.customer_id,
                details={"customer_name": customer.customer_name, "kyc_status": customer.kyc_status},
                request=request,
            )
            messages.success(request, f"Customer {customer.customer_id} created.")
            return redirect("customer_detail", customer_id=customer.customer_id)
    else:
        form = CustomerForm()
    return render(request, "customer_form.html", {"form": form, "active_page": "customers"})


# ---------------------------------------------------------------------------
# Transactions
# ---------------------------------------------------------------------------
@login_required
def transactions(request):
    queryset = Transaction.objects.select_related("customer", "account")
    q = request.GET.get("q", "").strip()
    customer_id = request.GET.get("customer", "").strip()
    account_id = request.GET.get("account", "").strip()
    direction = request.GET.get("direction", "").strip()
    status = request.GET.get("status", "").strip()
    anomalous = request.GET.get("anomalous", "").strip()
    min_amount = request.GET.get("min_amount", "").strip()
    max_amount = request.GET.get("max_amount", "").strip()
    date_from = request.GET.get("date_from", "").strip()
    date_to = request.GET.get("date_to", "").strip()

    if q:
        queryset = queryset.filter(
            Q(transaction_id__icontains=q)
            | Q(device_id__icontains=q)
            | Q(customer__customer_name__icontains=q)
        )
    if customer_id:
        queryset = queryset.filter(customer_id__iexact=customer_id)
    if account_id:
        queryset = queryset.filter(account_id__iexact=account_id)
    if direction:
        queryset = queryset.filter(transaction_direction=direction)
    if status:
        queryset = queryset.filter(transaction_status=status)
    if anomalous == "yes":
        queryset = queryset.filter(is_anomalous=True)
    if min_amount:
        queryset = queryset.filter(amount__gte=min_amount)
    if max_amount:
        queryset = queryset.filter(amount__lte=max_amount)
    if date_from:
        queryset = queryset.filter(transaction_timestamp__date__gte=date_from)
    if date_to:
        queryset = queryset.filter(transaction_timestamp__date__lte=date_to)

    page_obj, querystring = _paginate(request, queryset, 50)
    summary = queryset.aggregate(total=Sum("amount"), count=Count("transaction_id"))
    context = {
        "page_obj": page_obj,
        "querystring": querystring,
        "total": queryset.count(),
        "summary_total": summary["total"] or 0,
        "summary_count": summary["count"] or 0,
        "filters": {
            "q": q, "customer": customer_id, "account": account_id, "direction": direction,
            "status": status, "anomalous": anomalous, "min_amount": min_amount,
            "max_amount": max_amount, "date_from": date_from, "date_to": date_to,
        },
        "direction_choices": Transaction.Direction.choices,
        "status_choices": Transaction.Status.choices,
        "active_page": "transactions",
    }
    return render(request, "transactions.html", context)


# ---------------------------------------------------------------------------
# Alerts and investigation
# ---------------------------------------------------------------------------
@login_required
def alerts(request):
    queryset = _alerts_queryset()
    q = request.GET.get("q", "").strip()
    rule_code = request.GET.get("rule", "").strip()
    severity = request.GET.get("severity", "").strip()
    status = request.GET.get("status", "").strip()
    customer_id = request.GET.get("customer", "").strip()
    assignment = request.GET.get("assignment", "").strip()
    date_from = request.GET.get("date_from", "").strip()
    date_to = request.GET.get("date_to", "").strip()

    if q:
        queryset = queryset.filter(
            Q(title__icontains=q)
            | Q(customer__customer_id__icontains=q)
            | Q(device_id__icontains=q)
            | Q(dedupe_key__icontains=q)
        )
    if rule_code == "ML":
        queryset = queryset.filter(source=Alert.Source.ML)
    elif rule_code:
        queryset = queryset.filter(rule__code=rule_code)
    if severity:
        queryset = queryset.filter(severity=severity)
    if status:
        queryset = queryset.filter(status=status)
    if customer_id:
        queryset = queryset.filter(customer_id__iexact=customer_id)
    if assignment == "mine":
        queryset = queryset.filter(assigned_to=request.user)
    elif assignment == "unassigned":
        queryset = queryset.filter(assigned_to__isnull=True)
    if date_from:
        queryset = queryset.filter(created_at__date__gte=date_from)
    if date_to:
        queryset = queryset.filter(created_at__date__lte=date_to)

    page_obj, querystring = _paginate(request, queryset, 25)
    context = {
        "page_obj": page_obj,
        "querystring": querystring,
        "total": queryset.count(),
        "filters": {
            "q": q, "rule": rule_code, "severity": severity, "status": status,
            "customer": customer_id, "assignment": assignment,
            "date_from": date_from, "date_to": date_to,
        },
        "severity_choices": Alert.Severity.choices,
        "status_choices": Alert.Status.choices,
        "rule_choices": [("R1", "R1 - KYC gap"), ("R2", "R2 - Transaction burst"),
                         ("R3", "R3 - Rapid fund movement"), ("R4", "R4 - Shared device"),
                         ("ML", "ML - Isolation Forest")],
        "active_page": "alerts",
    }
    return render(request, "alerts.html", context)


ALLOWED_TRANSITIONS = {
    Alert.Status.NEW: {Alert.Status.UNDER_REVIEW, Alert.Status.ESCALATED},
    Alert.Status.UNDER_REVIEW: {Alert.Status.ESCALATED, Alert.Status.CLOSED},
    Alert.Status.ESCALATED: {Alert.Status.CLOSED, Alert.Status.UNDER_REVIEW},
    Alert.Status.CLOSED: set(),
}


@login_required
def alert_detail(request, pk: int):
    alert = get_object_or_404(_alerts_queryset(), pk=pk)
    links = (
        AlertTransaction.objects.filter(alert=alert)
        .select_related("transaction", "transaction__account")
        .order_by("transaction__transaction_timestamp")
    )
    supporting = [link.transaction for link in links]
    primary = next((t for t in supporting if t.transaction_direction), supporting[0] if supporting else None)

    history = []
    related_alerts = []
    device_customers = []
    if alert.customer_id:
        history = (
            alert.customer.transactions.select_related("account")
            .order_by("-transaction_timestamp")[:15]
        )
        related_alerts = _alerts_queryset().filter(customer_id=alert.customer_id).exclude(pk=alert.pk)[:10]
    if primary is not None:
        start = primary.transaction_timestamp - timedelta(hours=1)
        end = primary.transaction_timestamp + timedelta(hours=1)
        history_near = (
            Transaction.objects.filter(
                customer_id=primary.customer_id,
                transaction_timestamp__gte=start,
                transaction_timestamp__lte=end,
            )
            .exclude(transaction_id__in=[t.transaction_id for t in supporting])
            .select_related("account")
            .order_by("-transaction_timestamp")[:15]
        )
    else:
        history_near = Transaction.objects.none()
    if alert.device_id:
        device_customers = list(
            Transaction.objects.filter(device_id=alert.device_id)
            .values("customer_id", "customer__customer_name", "customer__kyc_status")
            .annotate(count=Count("transaction_id"))
            .order_by("-count")[:10]
        )

    form = InvestigationForm(initial={"assignee": alert.assigned_to_id})
    events = alert.events.select_related("user").all()
    feature_explanations = ml_service.ml_alert_explanations(alert)

    context = {
        "alert": alert,
        "primary": primary,
        "supporting_transactions": supporting,
        "customer": alert.customer,
        "account": alert.account,
        "history": history,
        "history_near": history_near,
        "related_alerts": related_alerts,
        "device_customers": device_customers,
        "form": form,
        "events": events,
        "feature_explanations": feature_explanations,
        "allowed_transitions": sorted(ALLOWED_TRANSITIONS.get(alert.status, set())),
        "can_investigate": can_investigate(request.user),
        "active_page": "alerts",
    }
    return render(request, "alert_detail.html", context)


@require_POST
@investigator_required
def alert_action(request, pk: int):
    alert = get_object_or_404(Alert, pk=pk)
    form = InvestigationForm(request.POST)
    if not form.is_valid():
        for error in form.errors.values():
            messages.error(request, " ".join(error))
        return redirect("alert_detail", pk=alert.pk)

    action = form.cleaned_data["action"]
    notes = (form.cleaned_data.get("notes") or "").strip()
    previous_status = alert.status

    if alert.status == Alert.Status.CLOSED and action != "note":
        messages.error(request, "This alert is closed. Add a note or contact an administrator.")
        return redirect("alert_detail", pk=alert.pk)

    if action == "note":
        InvestigationEvent.objects.create(
            alert=alert, user=request.user, action=InvestigationEvent.Action.NOTE, notes=notes
        )
        audit_service.log(
            user=request.user, action="INVESTIGATION_NOTE_ADDED", entity_type="Alert",
            entity_id=alert.pk, details={"note": notes}, request=request,
        )
        messages.success(request, "Investigation note added.")

    elif action == "assign":
        assignee = form.cleaned_data.get("assignee") or request.user
        if get_role(request.user) != ROLE_ADMIN and assignee != request.user:
            messages.error(request, "Only administrators can assign cases to other users.")
            return redirect("alert_detail", pk=alert.pk)
        alert.assigned_to = assignee
        alert.save(update_fields=["assigned_to", "updated_at"])
        InvestigationEvent.objects.create(
            alert=alert, user=request.user, action=InvestigationEvent.Action.ASSIGN,
            notes=f"Assigned to {assignee.username}.",
        )
        audit_service.log(
            user=request.user, action="ALERT_ASSIGNED", entity_type="Alert", entity_id=alert.pk,
            details={"assignee": assignee.username}, request=request,
        )
        messages.success(request, f"Case assigned to {assignee.username}.")

    else:  # status change / decision
        new_status = form.cleaned_data["status"]
        decision = (form.cleaned_data.get("decision") or "").strip()
        if new_status not in ALLOWED_TRANSITIONS.get(previous_status, set()):
            messages.error(
                request,
                f"Cannot move an alert from {previous_status.replace('_', ' ').lower()} "
                f"to {new_status.replace('_', ' ').lower()}.",
            )
            return redirect("alert_detail", pk=alert.pk)

        alert.status = new_status
        if decision:
            alert.decision = decision
        if new_status == Alert.Status.CLOSED:
            alert.closed_at = timezone.now()
        alert.save(update_fields=["status", "decision", "closed_at", "updated_at"])
        InvestigationEvent.objects.create(
            alert=alert, user=request.user, action=InvestigationEvent.Action.STATUS_CHANGE,
            notes=notes, from_status=previous_status, to_status=new_status,
        )
        audit_service.log(
            user=request.user, action="ALERT_STATUS_CHANGED", entity_type="Alert",
            entity_id=alert.pk,
            details={"from": previous_status, "to": new_status, "note": notes}, request=request,
        )
        if decision:
            InvestigationEvent.objects.create(
                alert=alert, user=request.user, action=InvestigationEvent.Action.DECISION,
                notes=decision, from_status=new_status, to_status=new_status,
            )
            audit_service.log(
                user=request.user, action="ALERT_DECISION_RECORDED", entity_type="Alert",
                entity_id=alert.pk, details={"decision": decision}, request=request,
            )
        messages.success(request, f"Alert status updated to {new_status.replace('_', ' ').lower()}.")

    return redirect("alert_detail", pk=alert.pk)


# ---------------------------------------------------------------------------
# Monitoring rules
# ---------------------------------------------------------------------------
@login_required
def monitoring_rules(request):
    rules = ensure_default_rules()
    rule_cards = [
        {"rule": rule, "form": RuleConfigForm(code=rule.code, config=rule.config)}
        for rule in rules
    ]
    context = {
        "rule_cards": rule_cards,
        "is_admin": get_role(request.user) == ROLE_ADMIN,
        "active_page": "rules",
    }
    return render(request, "monitoring_rules.html", context)


@require_POST
@admin_required
def rule_edit(request, code: str):
    rule = get_object_or_404(MonitoringRule, code=code)
    form = RuleConfigForm(request.POST, code=code, config=rule.config)
    if not form.is_valid():
        for field, errors in form.errors.items():
            for error in errors:
                messages.error(request, f"{field}: {error}")
        return redirect("monitoring_rules")

    previous = {"config": rule.config, "is_enabled": rule.is_enabled}
    rule.config = form.to_config()
    rule.is_enabled = form.cleaned_data["is_enabled"]
    rule.updated_by = request.user
    rule.save()
    audit_service.log(
        user=request.user, action="RULE_UPDATED", entity_type="MonitoringRule", entity_id=rule.code,
        details={
            "previous": previous,
            "current": {"config": rule.config, "is_enabled": rule.is_enabled},
            "note": form.cleaned_data.get("note", ""),
        },
        request=request,
    )
    messages.success(request, f"{rule.code} configuration saved.")
    return redirect("monitoring_rules")


@require_POST
@admin_required
def monitoring_run(request):
    summary = run_monitoring(user=request.user)
    messages.success(
        request,
        f"Monitoring finished: {summary['alerts_created']} new alerts from "
        f"{summary['transactions_evaluated']} transactions"
        + (f", {summary['ml']['alerts_created']} ML alerts." if summary.get("ml") else "."),
    )
    return redirect("alerts")


# ---------------------------------------------------------------------------
# Machine learning
# ---------------------------------------------------------------------------
@login_required
def ml_dashboard(request):
    metadata = ml_service.model_metadata()
    runs = ModelRun.objects.select_related("created_by").all()[:5]
    ml_alerts = (
        _alerts_queryset().filter(source=Alert.Source.ML).order_by("-anomaly_score")[:10]
    )
    feature_rows = []
    if metadata:
        baseline = metadata.get("feature_baseline") or {}
        for feature in metadata.get("feature_names", []):
            feature_rows.append(
                {
                    "name": feature,
                    "description": (metadata.get("feature_descriptions") or {}).get(feature, ""),
                    "baseline": baseline.get(feature, {}),
                }
            )

    context = {
        "metadata": metadata,
        "metadata_json": json.dumps(metadata, indent=2) if metadata else "",
        "runs": runs,
        "ml_alerts": ml_alerts,
        "feature_rows": feature_rows,
        "metrics": (metadata or {}).get("evaluation_metrics", {}),
        "last_trained": ml_service.last_trained_display(),
        "model_available": ml_service.model_available(),
        "is_admin": get_role(request.user) == ROLE_ADMIN,
        "active_page": "ml",
    }
    return render(request, "ml_dashboard.html", context)


@require_POST
@admin_required
def ml_train(request):
    if not (settings.PAYGUARD_DATA_DIR / "synthetic" / "transactions.csv").exists():
        messages.error(request, "No synthetic dataset found. Run generate_demo_data first.")
        return redirect("ml_dashboard")
    try:
        metadata = ml_service.train_model(created_by=request.user)
    except Exception as exc:  # surface training problems to the administrator
        messages.error(request, f"Model training failed: {exc}")
        return redirect("ml_dashboard")
    messages.success(
        request,
        f"Model {metadata['model_version']} trained. "
        f"Test recall {metadata['evaluation_metrics']['test']['recall']:.2f}, "
        f"precision {metadata['evaluation_metrics']['test']['precision']:.2f}.",
    )
    return redirect("ml_dashboard")


@require_POST
@admin_required
def ml_score(request):
    summary = ml_service.score_and_alert()
    if not summary.get("available"):
        messages.error(request, "No trained model is available.")
    else:
        messages.success(
            request,
            f"Scored {summary['scored']} transactions, {summary['flagged']} above threshold, "
            f"{summary['alerts_created']} new ML alerts.",
        )
    return redirect("ml_dashboard")


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------
def _report_context():
    alerts = Alert.objects.all()
    status_counts = {row["status"]: row["count"] for row in alerts.values("status").annotate(count=Count("id"))}
    severity_counts = {
        row["severity"]: row["count"] for row in alerts.values("severity").annotate(count=Count("id"))
    }
    rule_counts = {
        (row["rule__code"] or "ML"): row["count"]
        for row in alerts.values("rule__code").annotate(count=Count("id"))
    }
    decisions = alerts.exclude(decision="").count()
    metadata = ml_service.model_metadata() or {}
    first_day = timezone.localdate() - timedelta(days=29)
    daily = (
        alerts.filter(created_at__date__gte=first_day)
        .annotate(day=TruncDate("created_at"))
        .values("day")
        .annotate(count=Count("id"))
        .order_by("day")
    )
    return {
        "transactions_monitored": Transaction.objects.filter(
            transaction_status=Transaction.Status.SUCCESS
        ).count(),
        "transactions_total": Transaction.objects.count(),
        "alerts_total": alerts.count(),
        "rule_counts": rule_counts,
        "severity_counts": severity_counts,
        "status_counts": status_counts,
        "pending": alerts.exclude(status=Alert.Status.CLOSED).count(),
        "closed": status_counts.get(Alert.Status.CLOSED, 0),
        "escalated": status_counts.get(Alert.Status.ESCALATED, 0),
        "decisions_recorded": decisions,
        "ml_alerts": alerts.filter(source=Alert.Source.ML).count(),
        "model_metrics": metadata.get("evaluation_metrics", {}),
        "model_version": metadata.get("model_version", "No model trained"),
        "daily_alerts": list(daily),
        "investigation_events": InvestigationEvent.objects.count(),
    }


@login_required
def reports(request):
    context = _report_context()
    context["active_page"] = "reports"
    context["status_labels"] = [choice.label for choice in Alert.Status]
    context["status_values"] = [context["status_counts"].get(choice.value, 0) for choice in Alert.Status]
    return render(request, "reports.html", context)


@login_required
def report_export(request, kind: str):
    if kind == "alerts":
        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = 'attachment; filename="payguard_alerts.csv"'
        writer = csv.writer(response)
        writer.writerow([
            "alert_id", "source", "rule", "severity", "status", "customer_id", "account_id",
            "device_id", "title", "created_at", "assigned_to", "decision", "transactions",
        ])
        for alert in _alerts_queryset().order_by("id"):
            writer.writerow([
                alert.pk,
                alert.source,
                alert.rule.code if alert.rule else "ML",
                alert.severity,
                alert.status,
                alert.customer_id or "",
                alert.account_id or "",
                alert.device_id,
                alert.title,
                timezone.localtime(alert.created_at).isoformat(timespec="seconds"),
                alert.assigned_to.username if alert.assigned_to else "",
                alert.decision.replace("\n", " ") if alert.decision else "",
                " ".join(link.transaction_id for link in alert.alert_transactions.all()),
            ])
        return response

    if kind == "summary":
        context = _report_context()
        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = 'attachment; filename="payguard_summary.csv"'
        writer = csv.writer(response)
        writer.writerow(["metric", "value"])
        for key in ["transactions_monitored", "transactions_total", "alerts_total",
                    "pending", "closed", "escalated", "decisions_recorded", "ml_alerts"]:
            writer.writerow([key, context[key]])
        for code, count in sorted(context["rule_counts"].items()):
            writer.writerow([f"alerts_rule_{code}", count])
        for severity, count in sorted(context["severity_counts"].items()):
            writer.writerow([f"alerts_severity_{severity}", count])
        return response

    if kind == "transactions":
        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = 'attachment; filename="payguard_flagged_transactions.csv"'
        writer = csv.writer(response)
        writer.writerow(["transaction_id", "customer_id", "account_id", "timestamp", "direction",
                         "amount", "device_id", "status", "anomaly_score"])
        for txn in Transaction.objects.filter(is_anomalous=True).order_by("-anomaly_score"):
            writer.writerow([
                txn.transaction_id, txn.customer_id, txn.account_id,
                timezone.localtime(txn.transaction_timestamp).isoformat(timespec="seconds"),
                txn.transaction_direction, txn.amount, txn.device_id, txn.transaction_status,
                "" if txn.anomaly_score is None else f"{txn.anomaly_score:.6f}",
            ])
        return response

    messages.error(request, "Unknown report type.")
    return redirect("reports")


# ---------------------------------------------------------------------------
# Audit history
# ---------------------------------------------------------------------------
@audit_viewer_required
def audit_logs(request):
    queryset = AuditLog.objects.select_related("user")
    action = request.GET.get("action", "").strip()
    entity_type = request.GET.get("entity_type", "").strip()
    user_id = request.GET.get("user", "").strip()
    date_from = request.GET.get("date_from", "").strip()
    date_to = request.GET.get("date_to", "").strip()
    if action:
        queryset = queryset.filter(action__icontains=action)
    if entity_type:
        queryset = queryset.filter(entity_type__iexact=entity_type)
    if user_id:
        queryset = queryset.filter(user_id=user_id)
    if date_from:
        queryset = queryset.filter(created_at__date__gte=date_from)
    if date_to:
        queryset = queryset.filter(created_at__date__lte=date_to)

    page_obj, querystring = _paginate(request, queryset, 40)
    context = {
        "page_obj": page_obj,
        "querystring": querystring,
        "total": queryset.count(),
        "filters": {"action": action, "entity_type": entity_type, "user": user_id,
                    "date_from": date_from, "date_to": date_to},
        "users": get_user_model().objects.order_by("username"),
        "entity_types": AuditLog.objects.values_list("entity_type", flat=True).distinct(),
        "active_page": "audit",
    }
    return render(request, "audit_logs.html", context)


# ---------------------------------------------------------------------------
# CSV imports
# ---------------------------------------------------------------------------
@admin_required
def import_data(request):
    result = None
    if request.method == "POST":
        form = ImportForm(request.POST, request.FILES)
        if form.is_valid():
            try:
                result = import_service.import_csv(
                    form.cleaned_data["kind"],
                    form.cleaned_data["file"],
                    user=request.user,
                    request=request,
                )
                if result.get("fatal_error"):
                    messages.error(request, result["fatal_error"])
                else:
                    messages.success(
                        request,
                        f"Imported {result['imported_rows']} of {result['total_rows']} rows "
                        f"({result['rejected_rows']} rejected, {result['duplicate_rows']} duplicates).",
                    )
            except Exception as exc:  # pragma: no cover - defensive
                messages.error(request, f"Import failed: {exc}")
        else:
            messages.error(request, "Please correct the form errors.")
    else:
        form = ImportForm()

    context = {
        "form": form,
        "result": result,
        "batches": ImportBatch.objects.select_related("uploaded_by").all()[:10],
        "templates": [
            {"kind": "customer", "label": "Customers template"},
            {"kind": "account", "label": "Accounts template"},
            {"kind": "transaction", "label": "Transactions template"},
        ],
        "active_page": "imports",
    }
    return render(request, "import_data.html", context)


@admin_required
def download_template(request, kind: str):
    try:
        content = import_service.csv_template(kind)
    except KeyError:
        messages.error(request, "Unknown template.")
        return redirect("import_data")
    response = HttpResponse(content, content_type="text/csv")
    response["Content-Disposition"] = (
        f'attachment; filename="{import_service.template_filename(kind)}"'
    )
    return response
