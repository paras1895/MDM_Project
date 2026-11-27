"""Append-only audit logging."""

from __future__ import annotations

import logging
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from core.models import AuditLog

logger = logging.getLogger("payguard.audit")


def _serialisable(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _serialisable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_serialisable(v) for v in value]
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _client_ip(request) -> str | None:
    if request is None:
        return None
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


def log(
    *,
    user=None,
    action: str,
    entity_type: str = "",
    entity_id: str | int = "",
    details: dict | None = None,
    request=None,
) -> AuditLog | None:
    """Record an audit event. Audit failures never break the main workflow."""
    try:
        return AuditLog.objects.create(
            user=user if getattr(user, "is_authenticated", False) else None,
            action=action,
            entity_type=entity_type,
            entity_id=str(entity_id)[:64],
            details=_serialisable(details or {}),
            ip_address=_client_ip(request),
        )
    except Exception:  # pragma: no cover - defensive
        logger.exception("Failed to write audit log for action %s", action)
        return None
