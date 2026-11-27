"""Role helpers and view decorators.

Roles are enforced on the server for every protected view; templates only hide
buttons as a convenience.
"""

from __future__ import annotations

from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied

from core.models import Profile

ROLE_ADMIN = Profile.Role.ADMIN
ROLE_OFFICER = Profile.Role.OFFICER
ROLE_AUDITOR = Profile.Role.AUDITOR


def get_role(user) -> str:
    if not getattr(user, "is_authenticated", False):
        return ""
    if user.is_superuser:
        return ROLE_ADMIN
    try:
        return user.profile.role
    except Profile.DoesNotExist:
        return ROLE_OFFICER


def is_admin(user) -> bool:
    return get_role(user) == ROLE_ADMIN


def can_investigate(user) -> bool:
    return get_role(user) in {ROLE_ADMIN, ROLE_OFFICER}


def role_required(*roles: str):
    """Allow only the given roles (superusers are always administrators)."""

    def decorator(view):
        @login_required
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if get_role(request.user) not in roles:
                raise PermissionDenied("You do not have permission to access this page.")
            return view(request, *args, **kwargs)

        return wrapper

    return decorator


admin_required = role_required(ROLE_ADMIN)
investigator_required = role_required(ROLE_ADMIN, ROLE_OFFICER)
audit_viewer_required = role_required(ROLE_ADMIN, ROLE_AUDITOR)
