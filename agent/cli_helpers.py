"""Small helpers shared by the management commands (the terminal scripts in this project)."""

from django.contrib.auth import get_user_model
from django.core.management.base import CommandError


def get_owner(username: str | None):
    """Return the user who will own new records: the named user, or else the first superuser."""
    users = get_user_model().objects
    if username:
        try:
            return users.get(username=username)
        except get_user_model().DoesNotExist as exc:
            raise CommandError(f"No user named '{username}'.") from exc
    user = users.filter(is_superuser=True).order_by("id").first()
    if user is None:
        raise CommandError("No superuser found. Run createsuperuser or pass --username.")
    return user