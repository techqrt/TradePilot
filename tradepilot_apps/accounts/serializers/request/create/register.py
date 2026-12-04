from tradepilot_apps.accounts.dataclasses.request.create.register import Register
from tradepilot_apps.accounts.serializers.request.create.user import CreateUserSerializer


class RegisterSerializer(CreateUserSerializer):
    """Same fields and password rules as creating a user. The requested role is a request, not a grant: the account is
    stored as SALES and inactive, and the ADMIN who activates it chooses the role."""

    def create(self, validated_data: dict) -> Register:
        return Register(**validated_data)
