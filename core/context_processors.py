"""Template context shared by every page."""

from core.permissions import can_investigate, get_role, is_admin


def payguard_context(request):
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {"APP_NAME": "PayGuard"}
    return {
        "APP_NAME": "PayGuard",
        "user_role": get_role(user),
        "user_is_admin": is_admin(user),
        "user_can_investigate": can_investigate(user),
    }
