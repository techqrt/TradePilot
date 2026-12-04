from tradepilot_apps.common.mapper import ColumnMapper


class AccountUtils(ColumnMapper):
    mapped_columns_name = {
        "user_id": "userId",
        "email": "email",
        "name": "name",
        "role": "role",
        "is_active": "isActive",
        "last_login": "lastLogin",
        "created_at": "createdAt",
        "updated_at": "updatedAt",
    }


class UserDirectoryUtils(ColumnMapper):
    """What every signed-in person may know about a colleague: enough to choose an owner or an assignee, no address."""

    mapped_columns_name = {"user_id": "userId", "name": "name", "role": "role"}
