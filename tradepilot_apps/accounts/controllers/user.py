from drf_spectacular.utils import extend_schema
from rest_framework.decorators import api_view, authentication_classes, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from tradepilot_apps.accounts.permissions import IsAdminRole
from tradepilot_apps.accounts.serializers.request.create.register import RegisterSerializer
from tradepilot_apps.accounts.serializers.request.create.user import CreateUserSerializer
from tradepilot_apps.accounts.serializers.request.update.password import ChangePasswordSerializer
from tradepilot_apps.accounts.serializers.response.get.password_changed import PasswordChangedResponseSerializer
from tradepilot_apps.accounts.serializers.response.get.register import RegisterResponseSerializer
from tradepilot_apps.accounts.serializers.response.get.user_created import UserCreatedResponseSerializer
from tradepilot_apps.accounts.throttles import PasswordChangeThrottle, RegisterThrottle
from tradepilot_apps.accounts.views.user import UserView
from tradepilot_apps.common.serializer_validations import SerializerValidations
from tradepilot_apps.common.swagger import SwaggerPage


class UserViewController:
    @staticmethod
    @extend_schema(
        summary="Request an account (needs ADMIN activation)",
        description="Register an account. Open to anyone. The person chooses a role (SALES, MANAGER or ADMIN), "
        "but the account is created inactive and cannot sign in until an ADMIN activates it, so the role is "
        "only a request. The response is the same whether or not the email is already registered (202), and an "
        "existing account is never changed. Limited to 5 registrations an hour per address (429).",
        request=RegisterSerializer,
        responses=SwaggerPage.response(description="Registration received", success=202, response=RegisterResponseSerializer, throttled=True),
    )
    @api_view(["POST"])
    @authentication_classes([])
    @permission_classes([AllowAny])
    @throttle_classes([RegisterThrottle])
    @SerializerValidations(serializer=RegisterSerializer).validate
    def register(request: Request) -> Response:
        return UserView().register_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Create a user (ADMIN)",
        description="Create a user. ADMIN only. The initial password must pass the password rules; the new user "
        "should change it at first sign-in. Role defaults to SALES.",
        request=CreateUserSerializer,
        responses=SwaggerPage.response(description="The created user", success=201, response=UserCreatedResponseSerializer),
    )
    @api_view(["POST"])
    @permission_classes([IsAdminRole])
    @SerializerValidations(serializer=CreateUserSerializer).validate
    def create(request: Request) -> Response:
        return UserView().create_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Change your own password",
        description="Change the signed-in user's own password. Needs the current password. Signs the user out of "
        "every other session and returns a fresh token pair for this one. Throttled (429).",
        request=ChangePasswordSerializer,
        responses=SwaggerPage.response(description="A fresh token pair", response=PasswordChangedResponseSerializer, throttled=True),
    )
    @api_view(["PUT"])
    @permission_classes([IsAuthenticated])
    @throttle_classes([PasswordChangeThrottle])
    @SerializerValidations(serializer=ChangePasswordSerializer).validate
    def update_password(request: Request) -> Response:
        return UserView().change_password_extract(params=request.params)
