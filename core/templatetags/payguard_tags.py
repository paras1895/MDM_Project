"""Small presentation helpers for PayGuard templates."""

from __future__ import annotations

import json
from decimal import Decimal

from django import template
from django.utils.safestring import mark_safe

register = template.Library()


@register.filter
def severity_class(value: str) -> str:
    return f"badge-{str(value or '').lower()}"


@register.filter
def status_class(value: str) -> str:
    return f"badge-{str(value or '').lower()}"


@register.filter
def kyc_class(value: str) -> str:
    return f"badge-{str(value or '').lower()}"


@register.filter
def pretty_value(value) -> str:
    """Render JSON evidence values as compact readable text."""
    if value is None or value == "":
        return "—"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, (list, tuple)):
        return ", ".join(str(item) for item in value) if value else "—"
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, Decimal):
        return f"{value:,.2f}"
    if isinstance(value, float):
        return f"{value:,.2f}"
    return str(value)


@register.filter
def pretty_label(value: str) -> str:
    return str(value or "").replace("_", " ").capitalize()


@register.filter
def human_time(value) -> str:
    try:
        return value.strftime("%d %b %Y, %H:%M")
    except AttributeError:
        return str(value)


@register.simple_tag
def query_replace(request, **kwargs) -> str:
    """Build a querystring preserving current filters except overridden keys."""
    params = request.GET.copy()
    for key, value in kwargs.items():
        if value in (None, ""):
            params.pop(key, None)
        else:
            params[key] = value
    return params.urlencode()


@register.filter
def has_value(mapping, key):
    if not hasattr(mapping, "get"):
        return ""
    return mapping.get(key, "")


@register.filter
def json_pretty(value) -> str:
    try:
        return mark_safe(json.dumps(value, indent=2, default=str))
    except (TypeError, ValueError):
        return str(value)
