from tradepilot.constants import Constants
from tradepilot_apps.accounts.models import User
from tradepilot_apps.accounts.permissions import MANAGER_ROLES
from tradepilot_apps.common.exceptions import ForbiddenError


def assert_can_edit(user_id: int | None, created_by_id: int, owner_id: int | None = None) -> None:
    """Records are edited by the person who created them, the sales owner of the company, a MANAGER or an
    ADMIN. Everyone signed in can read (Section 9.5); this only limits changes."""
    user = User.get_active(user_id) if user_id is not None else None
    if user is None or not (user.user_id in (created_by_id, owner_id) or user.role in MANAGER_ROLES):
        raise ForbiddenError(Constants.only_creator_owner_or_manager)
