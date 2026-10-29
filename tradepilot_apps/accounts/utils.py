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
