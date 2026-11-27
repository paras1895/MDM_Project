"""Forms used by the PayGuard views."""

from __future__ import annotations

from django import forms
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth import get_user_model

from core.models import Alert, Customer, Profile
from core.services.rule_engine import DEFAULT_RULE_CONFIG

FORM_CONTROL = "form-control"
FORM_SELECT = "form-select"


class PayGuardLoginForm(AuthenticationForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].widget.attrs.update(
            {"class": FORM_CONTROL, "placeholder": "Username", "autofocus": True}
        )
        self.fields["password"].widget.attrs.update(
            {"class": FORM_CONTROL, "placeholder": "Password"}
        )


class CustomerForm(forms.ModelForm):
    class Meta:
        model = Customer
        fields = [
            "customer_id", "customer_name", "age", "email", "customer_since",
            "kyc_status", "kyc_last_verified", "customer_risk_score",
        ]
        widgets = {
            "customer_id": forms.TextInput(attrs={"class": FORM_CONTROL, "placeholder": "C201"}),
            "customer_name": forms.TextInput(attrs={"class": FORM_CONTROL}),
            "age": forms.NumberInput(attrs={"class": FORM_CONTROL, "min": 18, "max": 120}),
            "email": forms.EmailInput(attrs={"class": FORM_CONTROL}),
            "customer_since": forms.DateInput(attrs={"class": FORM_CONTROL, "type": "date"}),
            "kyc_status": forms.Select(attrs={"class": FORM_SELECT}),
            "kyc_last_verified": forms.DateInput(attrs={"class": FORM_CONTROL, "type": "date"}),
            "customer_risk_score": forms.NumberInput(
                attrs={"class": FORM_CONTROL, "min": 0, "max": 100}
            ),
        }

    def clean_customer_risk_score(self):
        score = self.cleaned_data["customer_risk_score"]
        if not 0 <= score <= 100:
            raise forms.ValidationError("Risk score must be between 0 and 100.")
        return score


class ImportForm(forms.Form):
    kind = forms.ChoiceField(
        choices=[
            ("customer", "Customers CSV"),
            ("account", "Accounts CSV"),
            ("transaction", "Transactions CSV"),
        ],
        widget=forms.Select(attrs={"class": FORM_SELECT}),
    )
    file = forms.FileField(
        widget=forms.ClearableFileInput(attrs={"class": FORM_CONTROL, "accept": ".csv"})
    )

    def clean_file(self):
        uploaded = self.cleaned_data["file"]
        if not uploaded.name.lower().endswith(".csv"):
            raise forms.ValidationError("Please upload a .csv file.")
        return uploaded


class RuleConfigForm(forms.Form):
    """One form per rule; the numeric thresholds are validated here."""

    is_enabled = forms.BooleanField(
        required=False,
        label="Rule enabled",
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )
    note = forms.CharField(
        required=False,
        label="Reason for change",
        widget=forms.TextInput(attrs={"class": FORM_CONTROL, "placeholder": "Optional audit note"}),
    )

    def __init__(self, *args, code: str, config: dict | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.code = code
        config = {**DEFAULT_RULE_CONFIG[code], **(config or {})}

        if code == "R1":
            self.fields["kyc_statuses"] = forms.MultipleChoiceField(
                choices=Customer.KYCStatus.choices,
                initial=config.get("kyc_statuses", []),
                label="KYC statuses that trigger the rule",
                widget=forms.SelectMultiple(attrs={"class": FORM_SELECT, "size": 4}),
            )
        elif code == "R2":
            self.fields["count_threshold"] = forms.IntegerField(
                min_value=1, max_value=1000, initial=config.get("count_threshold"),
                label="More than N outgoing transactions",
                widget=forms.NumberInput(attrs={"class": FORM_CONTROL}),
            )
            self.fields["window_minutes"] = forms.IntegerField(
                min_value=1, max_value=1440, initial=config.get("window_minutes"),
                label="Rolling window (minutes)",
                widget=forms.NumberInput(attrs={"class": FORM_CONTROL}),
            )
        elif code == "R3":
            self.fields["min_incoming_amount"] = forms.DecimalField(
                min_value=1, max_digits=14, decimal_places=2,
                initial=config.get("min_incoming_amount"),
                label="Minimum incoming amount (INR)",
                widget=forms.NumberInput(attrs={"class": FORM_CONTROL, "step": "0.01"}),
            )
            self.fields["movement_percent"] = forms.DecimalField(
                min_value=1, max_value=100, max_digits=5, decimal_places=2,
                initial=config.get("movement_percent"),
                label="Percentage of funds moved out",
                widget=forms.NumberInput(attrs={"class": FORM_CONTROL, "step": "0.01"}),
            )
            self.fields["window_minutes"] = forms.IntegerField(
                min_value=1, max_value=1440, initial=config.get("window_minutes"),
                label="Rolling window (minutes)",
                widget=forms.NumberInput(attrs={"class": FORM_CONTROL}),
            )
        elif code == "R4":
            self.fields["min_distinct_customers"] = forms.IntegerField(
                min_value=2, max_value=100, initial=config.get("min_distinct_customers"),
                label="Minimum distinct customers per device",
                widget=forms.NumberInput(attrs={"class": FORM_CONTROL}),
            )
            self.fields["window_hours"] = forms.IntegerField(
                min_value=1, max_value=720, initial=config.get("window_hours"),
                label="Rolling window (hours)",
                widget=forms.NumberInput(attrs={"class": FORM_CONTROL}),
            )
        else:  # pragma: no cover
            raise ValueError(f"Unknown rule code {code}")

    def to_config(self) -> dict:
        """Return the configuration dict to persist (keeps non-editable keys)."""
        data = self.cleaned_data
        if self.code == "R1":
            return {"kyc_statuses": list(data["kyc_statuses"])}
        if self.code == "R2":
            return {
                "count_threshold": int(data["count_threshold"]),
                "window_minutes": int(data["window_minutes"]),
                "comparison": ">",
            }
        if self.code == "R3":
            return {
                "min_incoming_amount": float(data["min_incoming_amount"]),
                "movement_percent": float(data["movement_percent"]),
                "window_minutes": int(data["window_minutes"]),
            }
        return {
            "min_distinct_customers": int(data["min_distinct_customers"]),
            "window_hours": int(data["window_hours"]),
        }


class InvestigationForm(forms.Form):
    action = forms.ChoiceField(
        choices=[
            ("note", "Add investigation note"),
            ("assign", "Assign case"),
            ("status", "Update status / record decision"),
        ],
        widget=forms.Select(attrs={"class": FORM_SELECT}),
    )
    notes = forms.CharField(
        required=False,
        label="Note / findings",
        widget=forms.Textarea(attrs={"class": FORM_CONTROL, "rows": 3}),
    )
    status = forms.ChoiceField(
        required=False,
        choices=[("", "---------")] + [
            (Alert.Status.UNDER_REVIEW, "Under review"),
            (Alert.Status.ESCALATED, "Escalated"),
            (Alert.Status.CLOSED, "Closed"),
        ],
        widget=forms.Select(attrs={"class": FORM_SELECT}),
    )
    decision = forms.CharField(
        required=False,
        label="Decision",
        widget=forms.Textarea(attrs={"class": FORM_CONTROL, "rows": 2}),
    )
    assignee = forms.ModelChoiceField(
        required=False,
        queryset=get_user_model().objects.filter(
            is_active=True, profile__role__in=[Profile.Role.OFFICER, Profile.Role.ADMIN]
        ).order_by("username"),
        widget=forms.Select(attrs={"class": FORM_SELECT}),
        label="Assign to",
    )

    def clean(self):
        cleaned = super().clean()
        action = cleaned.get("action")
        if action == "note" and not cleaned.get("notes"):
            raise forms.ValidationError("A note is required when adding an investigation note.")
        if action == "status" and not cleaned.get("status"):
            raise forms.ValidationError("Choose a new status.")
        if cleaned.get("status") == "CLOSED" and not cleaned.get("decision"):
            raise forms.ValidationError("A decision is required to close an alert.")
        return cleaned
