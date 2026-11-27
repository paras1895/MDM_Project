"""Load the generated synthetic dataset into the database and create demo users."""

from __future__ import annotations

import secrets
from datetime import datetime
from decimal import Decimal

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction as db_transaction

from core.models import Alert, BankAccount, Customer, Profile, Transaction
from core.services import audit_service

DEMO_USERS = [
    ("admin", Profile.Role.ADMIN, True),
    ("officer", Profile.Role.OFFICER, False),
    ("auditor", Profile.Role.AUDITOR, False),
]


def reset_business_data() -> None:
    """Delete alerts and banking data (audit history is intentionally kept)."""
    with db_transaction.atomic():
        Alert.objects.all().delete()
        Transaction.objects.all().delete()
        BankAccount.objects.all().delete()
        Customer.objects.all().delete()


def import_generated_dataset(dataset: dict, *, reset: bool = False) -> dict:
    """Insert the generated frames using bulk operations (idempotent)."""
    customers_df = dataset["customers"]
    accounts_df = dataset["accounts"]
    transactions_df = dataset["transactions"]

    if reset:
        reset_business_data()

    customers = [
        Customer(
            customer_id=row.customer_id,
            customer_name=row.customer_name,
            age=int(row.age) if row.age == row.age else None,
            email=row.email or "",
            customer_since=datetime.fromisoformat(str(row.customer_since)).date()
            if str(row.customer_since) not in {"", "nan", "None"}
            else None,
            kyc_status=row.kyc_status,
            kyc_last_verified=(
                datetime.fromisoformat(str(row.kyc_last_verified)).date()
                if str(row.kyc_last_verified) not in {"", "nan", "None"}
                else None
            ),
            customer_risk_score=int(row.customer_risk_score),
        )
        for row in customers_df.itertuples(index=False)
    ]
    accounts = [
        BankAccount(
            account_id=row.account_id,
            customer_id=row.customer_id,
            account_type=row.account_type,
            account_status=row.account_status,
            account_risk_score=int(row.account_risk_score),
            currency=row.currency,
        )
        for row in accounts_df.itertuples(index=False)
    ]
    transactions = [
        Transaction(
            transaction_id=row.transaction_id,
            account_id=row.account_id,
            customer_id=row.customer_id,
            transaction_timestamp=datetime.fromisoformat(row.transaction_timestamp),
            transaction_type=row.transaction_type,
            transaction_direction=row.transaction_direction,
            amount=Decimal(str(row.amount)),
            sender_account=row.sender_account,
            receiver_account=row.receiver_account,
            device_id=row.device_id,
            channel=row.channel,
            transaction_status=row.transaction_status,
        )
        for row in transactions_df.itertuples(index=False)
    ]

    with db_transaction.atomic():
        Customer.objects.bulk_create(customers, batch_size=1000, ignore_conflicts=True)
        BankAccount.objects.bulk_create(accounts, batch_size=1000, ignore_conflicts=True)
        Transaction.objects.bulk_create(transactions, batch_size=1000, ignore_conflicts=True)

    counts = {
        "customers": Customer.objects.count(),
        "accounts": BankAccount.objects.count(),
        "transactions": Transaction.objects.count(),
    }
    audit_service.log(
        action="DEMO_DATASET_IMPORTED",
        entity_type="Dataset",
        details={"reset": reset, **counts},
    )
    return counts


def reset_demo_passwords() -> dict:
    """Set every demo account's password to the configured demo password.

    Useful when the password was changed, forgotten, or when the demo users were
    created before ``PAYGUARD_DEMO_PASSWORD`` was configured.
    """
    from django.contrib.auth import get_user_model

    User = get_user_model()
    password = settings.PAYGUARD_DEMO_PASSWORD
    generated = None
    if not password:
        password = secrets.token_urlsafe(12)
        generated = password

    updated = []
    for username, role, is_admin in DEMO_USERS:
        user, _ = User.objects.get_or_create(
            username=username, defaults={"email": f"{username}@payguard.example"}
        )
        user.set_password(password)
        user.is_active = True
        if is_admin:
            user.is_staff = True
            user.is_superuser = True
        user.save()
        Profile.objects.update_or_create(user=user, defaults={"role": role})
        updated.append({"username": username, "role": role})

    audit_service.log(
        action="DEMO_PASSWORDS_RESET",
        entity_type="User",
        details={"users": [entry["username"] for entry in updated]},
    )
    return {
        "users": updated,
        "password": password,
        "password_was_generated": generated is not None,
    }


def ensure_demo_users() -> dict:
    """Create admin/officer/auditor users with their roles.

    The password comes from ``PAYGUARD_DEMO_PASSWORD``. If it is not configured a
    random password is generated and returned once so it can be shown to the user;
    it is never stored in source code.
    """
    User = get_user_model()
    password = settings.PAYGUARD_DEMO_PASSWORD
    generated = None
    if not password:
        password = secrets.token_urlsafe(12)
        generated = password

    created_users = []
    for username, role, is_admin in DEMO_USERS:
        user, created = User.objects.get_or_create(
            username=username,
            defaults={"email": f"{username}@payguard.example"},
        )
        if created:
            user.set_password(password)
            if is_admin:
                user.is_staff = True
                user.is_superuser = True
            user.save()
        Profile.objects.update_or_create(user=user, defaults={"role": role})
        created_users.append({"username": username, "role": role, "created": created})

    audit_service.log(
        action="DEMO_USERS_ENSURED",
        entity_type="User",
        details={"users": [u["username"] for u in created_users]},
    )
    return {
        "users": created_users,
        "password": password,
        "password_was_generated": generated is not None,
    }
