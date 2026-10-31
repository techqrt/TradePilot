from rest_framework.permissions import BasePermission
from rest_framework.request import Request

from tradepilot_apps.accounts.models import UserRole

MANAGER_ROLES = (UserRole.MANAGER, UserRole.ADMIN)


class IsAdminRole(BasePermission):
    """Only signed-in users with the ADMIN role."""

    def has_permission(self, request: Request, view) -> bool:
        user = request.user
        return bool(user and user.is_authenticated and user.role == UserRole.ADMIN)


class IsManagerOrAdminRole(BasePermission):
    """Only signed-in users with the MANAGER or ADMIN role."""

    def has_permission(self, request: Request, view) -> bool:
        user = request.user
        return bool(user and user.is_authenticated and user.role in MANAGER_ROLES)
