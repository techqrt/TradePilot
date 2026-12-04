from tradepilot_apps.accounts.dataclasses.request.get.user import GetAllUsers
from tradepilot_apps.accounts.models import UserRole
from tradepilot_apps.common.serializers.fields import StrictChoiceField
from tradepilot_apps.common.serializers.request.get_all import FilteredGetAllSerializer


class GetAllUsersSerializer(FilteredGetAllSerializer):
    dataclass_type = GetAllUsers
    filter_names = ("role",)

    role = StrictChoiceField(choices=UserRole.choices, required=False, allow_blank=True, default=None)
