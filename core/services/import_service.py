"""CSV upload, validation and idempotent import."""

from __future__ import annotations

import csv
import io
import logging
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction as db_transaction

from core.models import BankAccount, Customer, ImportBatch, Transaction
from core.services import audit_service

logger = logging.getLogger("payguard.import")

MAX_ERRORS_RECORDED = 500

CUSTOMER_COLUMNS = [
    "customer_id", "customer_name", "age", "email", "customer_since",
    "kyc_status", "kyc_last_verified", "customer_risk_score",
]
ACCOUNT_COLUMNS = [
    "account_id", "customer_id", "account_type", "account_status",
    "account_risk_score", "currency",
]
TRANSACTION_COLUMNS = [
    "transaction_id", "account_id", "customer_id", "transaction_timestamp",
    "transaction_type", "transaction_direction", "amount", "sender_account",
    "receiver_account", "device_id", "channel", "transaction_status",
]

CSV_TEMPLATES = {
    "customer": {
        "columns": CUSTOMER_COLUMNS,
        "sample": [
            "C900", "Asha Verma", "34", "asha.verma@example.com", "2021-04-18",
            "VERIFIED", "2025-11-02", "24",
        ],
        "label": "customers",
    },
    "account": {
        "columns": ACCOUNT_COLUMNS,
        "sample": ["A9901", "C900", "SAVINGS", "ACTIVE", "18", "INR"],
        "label": "accounts",
    },
    "transaction": {
        "columns": TRANSACTION_COLUMNS,
        "sample": [
            "TXN9000001", "A9901", "C900", "2026-09-05T10:15:00+05:30", "UPI", "DEBIT",
            "1250.00", "A9901", "A1002", "DEV-900001", "MOBILE", "SUCCESS",
        ],
        "label": "transactions",
    },
}

VALID_KYC = {choice.value for choice in Customer.KYCStatus}
VALID_ACCOUNT_TYPE = {choice.value for choice in BankAccount.AccountType}
VALID_ACCOUNT_STATUS = {choice.value for choice in BankAccount.AccountStatus}
VALID_DIRECTION = {choice.value for choice in Transaction.Direction}
VALID_STATUS = {choice.value for choice in Transaction.Status}


def csv_template(kind: str) -> str:
    spec = CSV_TEMPLATES[kind]
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(spec["columns"])
    writer.writerow(spec["sample"])
    return buffer.getvalue()


class ImportValidationError(Exception):
    """Fatal, file-level error (wrong type, missing columns, too large)."""


def _read_rows(uploaded_file) -> tuple[list[dict[str, str]], list[str]]:
    name = getattr(uploaded_file, "name", "")
    if not name.lower().endswith(".csv"):
        raise ImportValidationError("Only .csv files are accepted.")
    size = getattr(uploaded_file, "size", 0)
    from django.conf import settings

    if size and size > settings.PAYGUARD_MAX_UPLOAD_BYTES:
        raise ImportValidationError(
            f"File is too large ({size} bytes). Maximum is {settings.PAYGUARD_MAX_UPLOAD_BYTES} bytes."
        )
    raw = uploaded_file.read()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ImportValidationError("File must be UTF-8 encoded CSV text.") from exc
    reader = csv.DictReader(io.StringIO(text))
    headers = [header.strip() for header in (reader.fieldnames or [])]
    rows = []
    for raw_row in reader:
        rows.append({(k or "").strip(): (v or "").strip() for k, v in raw_row.items()})
    if not rows:
        raise ImportValidationError("The CSV file contains a header but no data rows.")
    return rows, headers


def _parse_date(value: str) -> date:
    return date.fromisoformat(value)


def _parse_timestamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError(
            "Timestamp must include a timezone offset, for example 2026-09-05T10:15:00+05:30."
        )
    return parsed


def _validate_customer_row(row: dict[str, str], seen: set[str]) -> list[str]:
    errors = []
    customer_id = row.get("customer_id", "")
    if not customer_id:
        errors.append("customer_id is required.")
    elif len(customer_id) > 20:
        errors.append("customer_id must be 20 characters or fewer.")
    elif customer_id in seen:
        errors.append(f"Duplicate customer_id {customer_id} in the file.")
    if not row.get("customer_name"):
        errors.append("customer_name is required.")
    if row.get("age"):
        try:
            age = int(row["age"])
            if not 18 <= age <= 120:
                errors.append("age must be between 18 and 120.")
        except ValueError:
            errors.append("age must be an integer.")
    if row.get("email"):
        try:
            validate_email(row["email"])
        except ValidationError:
            errors.append("email is not valid.")
    for field in ("customer_since", "kyc_last_verified"):
        if row.get(field):
            try:
                _parse_date(row[field])
            except ValueError:
                errors.append(f"{field} must be an ISO date (YYYY-MM-DD).")
    if row.get("kyc_status") and row["kyc_status"] not in VALID_KYC:
        errors.append(f"kyc_status must be one of {sorted(VALID_KYC)}.")
    if not row.get("kyc_status"):
        errors.append("kyc_status is required.")
    if row.get("customer_risk_score", "") != "":
        try:
            risk = int(row["customer_risk_score"])
            if not 0 <= risk <= 100:
                errors.append("customer_risk_score must be between 0 and 100.")
        except ValueError:
            errors.append("customer_risk_score must be an integer.")
    return errors


def _validate_account_row(row: dict[str, str], seen: set[str], customer_ids: set[str]) -> list[str]:
    errors = []
    account_id = row.get("account_id", "")
    if not account_id:
        errors.append("account_id is required.")
    elif account_id in seen:
        errors.append(f"Duplicate account_id {account_id} in the file.")
    customer_id = row.get("customer_id", "")
    if not customer_id:
        errors.append("customer_id is required.")
    elif customer_id not in customer_ids:
        errors.append(f"Unknown customer_id {customer_id}.")
    if row.get("account_type") and row["account_type"] not in VALID_ACCOUNT_TYPE:
        errors.append(f"account_type must be one of {sorted(VALID_ACCOUNT_TYPE)}.")
    if not row.get("account_type"):
        errors.append("account_type is required.")
    if row.get("account_status") and row["account_status"] not in VALID_ACCOUNT_STATUS:
        errors.append(f"account_status must be one of {sorted(VALID_ACCOUNT_STATUS)}.")
    if not row.get("account_status"):
        errors.append("account_status is required.")
    if row.get("account_risk_score", "") != "":
        try:
            risk = int(row["account_risk_score"])
            if not 0 <= risk <= 100:
                errors.append("account_risk_score must be between 0 and 100.")
        except ValueError:
            errors.append("account_risk_score must be an integer.")
    if row.get("currency") and len(row["currency"]) != 3:
        errors.append("currency must be a 3-letter ISO code.")
    return errors


def _validate_transaction_row(
    row: dict[str, str], seen: set[str], account_customers: dict[str, str]
) -> list[str]:
    errors = []
    transaction_id = row.get("transaction_id", "")
    if not transaction_id:
        errors.append("transaction_id is required.")
    elif transaction_id in seen:
        errors.append(f"Duplicate transaction_id {transaction_id} in the file.")
    account_id = row.get("account_id", "")
    customer_id = row.get("customer_id", "")
    if account_id not in account_customers:
        errors.append(f"Unknown account_id {account_id}.")
    elif customer_id and account_customers[account_id] != customer_id:
        errors.append(
            f"customer_id {customer_id} does not own account {account_id} "
            f"(owner is {account_customers[account_id]})."
        )
    if not row.get("transaction_timestamp"):
        errors.append("transaction_timestamp is required.")
    else:
        try:
            _parse_timestamp(row["transaction_timestamp"])
        except ValueError as exc:
            errors.append(str(exc))
    if row.get("transaction_direction") not in VALID_DIRECTION:
        errors.append(f"transaction_direction must be one of {sorted(VALID_DIRECTION)}.")
    if row.get("transaction_status") not in VALID_STATUS:
        errors.append(f"transaction_status must be one of {sorted(VALID_STATUS)}.")
    if not row.get("transaction_type"):
        errors.append("transaction_type is required.")
    try:
        amount = Decimal(row.get("amount", ""))
        if amount <= 0:
            errors.append("amount must be greater than zero.")
        elif amount > Decimal("1000000000000"):
            errors.append("amount is unrealistically large.")
    except (InvalidOperation, ValueError):
        errors.append("amount must be a decimal number.")
    return errors


def _rows_to_dicts(rows, kind) -> list[dict]:
    """Convert validated CSV rows into model instances."""
    records = []
    for row in rows:
        if kind == "customer":
            records.append(
                Customer(
                    customer_id=row["customer_id"],
                    customer_name=row["customer_name"],
                    age=int(row["age"]) if row.get("age") else None,
                    email=row.get("email", ""),
                    customer_since=_parse_date(row["customer_since"]) if row.get("customer_since") else None,
                    kyc_status=row["kyc_status"],
                    kyc_last_verified=(
                        _parse_date(row["kyc_last_verified"])
                        if row.get("kyc_last_verified")
                        else None
                    ),
                    customer_risk_score=(
                        int(row["customer_risk_score"]) if row.get("customer_risk_score") else 0
                    ),
                )
            )
        elif kind == "account":
            records.append(
                BankAccount(
                    account_id=row["account_id"],
                    customer_id=row["customer_id"],
                    account_type=row["account_type"],
                    account_status=row["account_status"],
                    account_risk_score=(
                        int(row["account_risk_score"]) if row.get("account_risk_score") else 0
                    ),
                    currency=row.get("currency") or "INR",
                )
            )
        else:
            records.append(
                Transaction(
                    transaction_id=row["transaction_id"],
                    account_id=row["account_id"],
                    customer_id=row["customer_id"],
                    transaction_timestamp=_parse_timestamp(row["transaction_timestamp"]),
                    transaction_type=row["transaction_type"],
                    transaction_direction=row["transaction_direction"],
                    amount=Decimal(row["amount"]),
                    sender_account=row.get("sender_account", ""),
                    receiver_account=row.get("receiver_account", ""),
                    device_id=row.get("device_id", ""),
                    channel=row.get("channel", ""),
                    transaction_status=row["transaction_status"],
                )
            )
    return records


def import_csv(kind: str, uploaded_file, *, user=None, request=None) -> dict:
    """Validate and import one CSV file.

    Returns a statistics dictionary and always records an ``ImportBatch`` row.
    Valid rows are written inside a single database transaction.
    """
    if kind not in CSV_TEMPLATES:
        raise ValueError(f"Unknown import kind: {kind}")
    columns = CSV_TEMPLATES[kind]["columns"]
    result = {
        "kind": kind,
        "file_name": getattr(uploaded_file, "name", "upload.csv"),
        "total_rows": 0,
        "imported_rows": 0,
        "rejected_rows": 0,
        "duplicate_rows": 0,
        "errors": [],
        "fatal_error": "",
    }

    try:
        rows, headers = _read_rows(uploaded_file)
    except ImportValidationError as exc:
        result["fatal_error"] = str(exc)
        ImportBatch.objects.create(
            kind=kind.upper(),
            file_name=result["file_name"],
            uploaded_by=user,
            errors=[{"row": 0, "field": "", "message": str(exc)}],
            status=ImportBatch.Status.FAILED,
        )
        audit_service.log(
            user=user, action="CSV_IMPORT_FAILED", entity_type="ImportBatch",
            details={"kind": kind, "file_name": result["file_name"], "error": str(exc)},
            request=request,
        )
        return result

    missing = [column for column in columns if column not in headers]
    if missing:
        message = f"Missing required columns: {', '.join(missing)}"
        result["fatal_error"] = message
        ImportBatch.objects.create(
            kind=kind.upper(),
            file_name=result["file_name"],
            uploaded_by=user,
            total_rows=len(rows),
            errors=[{"row": 0, "field": "", "message": message}],
            status=ImportBatch.Status.FAILED,
        )
        audit_service.log(
            user=user, action="CSV_IMPORT_FAILED", entity_type="ImportBatch",
            details={"kind": kind, "file_name": result["file_name"], "error": message},
            request=request,
        )
        return result

    result["total_rows"] = len(rows)

    # Reference data used for relationship checks.
    customer_ids = set(Customer.objects.values_list("customer_id", flat=True))
    account_customers = dict(
        BankAccount.objects.values_list("account_id", "customer_id")
    )

    valid_rows: list[dict[str, str]] = []
    seen_ids: set[str] = set()
    id_field = {"customer": "customer_id", "account": "account_id", "transaction": "transaction_id"}[kind]

    for index, row in enumerate(rows, start=2):  # header occupies row 1
        if kind == "customer":
            errors = _validate_customer_row(row, seen_ids)
        elif kind == "account":
            errors = _validate_account_row(row, seen_ids, customer_ids)
        else:
            errors = _validate_transaction_row(row, seen_ids, account_customers)
        if errors:
            result["rejected_rows"] += 1
            if len(result["errors"]) < MAX_ERRORS_RECORDED:
                for message in errors:
                    result["errors"].append({"row": index, "field": "", "message": message})
            continue
        seen_ids.add(row[id_field])
        valid_rows.append(row)

    if not valid_rows:
        result["fatal_error"] = "No valid rows found; nothing was imported."
        ImportBatch.objects.create(
            kind=kind.upper(),
            file_name=result["file_name"],
            uploaded_by=user,
            total_rows=result["total_rows"],
            rejected_rows=result["rejected_rows"],
            errors=result["errors"],
            status=ImportBatch.Status.FAILED,
        )
        audit_service.log(
            user=user, action="CSV_IMPORT_FAILED", entity_type="ImportBatch",
            details={"kind": kind, "file_name": result["file_name"],
                     "rejected_rows": result["rejected_rows"]},
            request=request,
        )
        return result

    # Skip identifiers that already exist (idempotent re-upload).
    if kind == "customer":
        existing = set(
            Customer.objects.filter(
                customer_id__in=[row["customer_id"] for row in valid_rows]
            ).values_list("customer_id", flat=True)
        )
    elif kind == "account":
        existing = set(
            BankAccount.objects.filter(
                account_id__in=[row["account_id"] for row in valid_rows]
            ).values_list("account_id", flat=True)
        )
    else:
        existing = set(
            Transaction.objects.filter(
                transaction_id__in=[row["transaction_id"] for row in valid_rows]
            ).values_list("transaction_id", flat=True)
        )
    result["duplicate_rows"] = len(existing)
    new_rows = [row for row in valid_rows if row[id_field] not in existing]

    try:
        with db_transaction.atomic():
            records = _rows_to_dicts(new_rows, kind)
            model = {"customer": Customer, "account": BankAccount, "transaction": Transaction}[kind]
            model.objects.bulk_create(records, batch_size=1000, ignore_conflicts=True)
            result["imported_rows"] = len(records)
    except Exception as exc:  # database constraint or unexpected error
        logger.exception("CSV import failed for %s", kind)
        result["fatal_error"] = f"Import aborted, no rows were written: {exc}"
        result["imported_rows"] = 0
        result["rejected_rows"] += len(new_rows)
        ImportBatch.objects.create(
            kind=kind.upper(),
            file_name=result["file_name"],
            uploaded_by=user,
            total_rows=result["total_rows"],
            rejected_rows=result["rejected_rows"],
            errors=result["errors"] + [{"row": 0, "field": "", "message": str(exc)}],
            status=ImportBatch.Status.FAILED,
        )
        audit_service.log(
            user=user, action="CSV_IMPORT_FAILED", entity_type="ImportBatch",
            details={"kind": kind, "error": str(exc)}, request=request,
        )
        return result

    status = ImportBatch.Status.COMPLETED
    if result["rejected_rows"]:
        status = ImportBatch.Status.PARTIAL
    ImportBatch.objects.create(
        kind=kind.upper(),
        file_name=result["file_name"],
        uploaded_by=user,
        total_rows=result["total_rows"],
        imported_rows=result["imported_rows"],
        rejected_rows=result["rejected_rows"],
        duplicate_rows=result["duplicate_rows"],
        errors=result["errors"],
        status=status,
    )
    result["status"] = status
    audit_service.log(
        user=user,
        action="CSV_IMPORT_COMPLETED",
        entity_type="ImportBatch",
        entity_id=kind,
        details={
            "kind": kind,
            "file_name": result["file_name"],
            "total_rows": result["total_rows"],
            "imported_rows": result["imported_rows"],
            "rejected_rows": result["rejected_rows"],
            "duplicate_rows": result["duplicate_rows"],
        },
        request=request,
    )
    return result


def template_filename(kind: str) -> str:
    return f"payguard_{CSV_TEMPLATES[kind]['label']}_template.csv"


__all__ = [
    "CSV_TEMPLATES",
    "ImportValidationError",
    "csv_template",
    "import_csv",
    "template_filename",
]
