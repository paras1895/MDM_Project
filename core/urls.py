"""PayGuard URL routes."""

from django.urls import path

from core import views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("login/", views.PayGuardLoginView.as_view(), name="login"),
    path("logout/", views.PayGuardLogoutView.as_view(), name="logout"),

    path("customers/", views.customers, name="customers"),
    path("customers/add/", views.customer_create, name="customer_create"),
    path("customers/<str:customer_id>/", views.customer_detail, name="customer_detail"),

    path("transactions/", views.transactions, name="transactions"),

    path("alerts/", views.alerts, name="alerts"),
    path("alerts/<int:pk>/", views.alert_detail, name="alert_detail"),
    path("alerts/<int:pk>/action/", views.alert_action, name="alert_action"),

    path("monitoring-rules/", views.monitoring_rules, name="monitoring_rules"),
    path("monitoring-rules/<str:code>/edit/", views.rule_edit, name="rule_edit"),
    path("monitoring/run/", views.monitoring_run, name="monitoring_run"),

    path("ml/", views.ml_dashboard, name="ml_dashboard"),
    path("ml/train/", views.ml_train, name="ml_train"),
    path("ml/score/", views.ml_score, name="ml_score"),

    path("reports/", views.reports, name="reports"),
    path("reports/export/<str:kind>/", views.report_export, name="report_export"),

    path("audit-logs/", views.audit_logs, name="audit_logs"),

    path("imports/", views.import_data, name="import_data"),
    path("imports/template/<str:kind>/", views.download_template, name="download_template"),
]
