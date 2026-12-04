from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import api_view, authentication_classes, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from tradepilot_apps.accounts.models import UserRole
from tradepilot_apps.accounts.permissions import IsAdminRole
from tradepilot_apps.accounts.serializers.request.create.register import RegisterSerializer
from tradepilot_apps.accounts.serializers.request.create.user import CreateUserSerializer
from tradepilot_apps.accounts.serializers.request.get.user import GetAllUsersSerializer
from tradepilot_apps.accounts.serializers.request.update.password import ChangePasswordSerializer
from tradepilot_apps.accounts.serializers.request.update.user import ResetPasswordSerializer, UpdateUserSerializer
from tradepilot_apps.accounts.serializers.response.get.password_changed import PasswordChangedResponseSerializer
from tradepilot_apps.accounts.serializers.response.get.register import RegisterResponseSerializer
from tradepilot_apps.accounts.serializers.response.get.user_created import UserCreatedResponseSerializer
from tradepilot_apps.accounts.serializers.response.get.user_updated import UserUpdatedResponseSerializer
from tradepilot_apps.accounts.serializers.response.get_all.user import UserListResponseSerializer
from tradepilot_apps.accounts.throttles import PasswordChangeThrottle, RegisterThrottle
from tradepilot_apps.accounts.views.user import UserView
from tradepilot_apps.common.serializer_validations import SerializerValidations
from tradepilot_apps.common.serializers.response import EnvelopeSerializer
from tradepilot_apps.common.swagger import SwaggerPage


class UserViewController:
    @staticmethod
    @extend_schema(
        summary="Request an account (needs ADMIN activation)",
        description="Register an account. Open to anyone. The account is created inactive and stored as SALES whatever role "
        "is asked for; an ADMIN activates it and chooses the role (`auth/user/update`). The response is the same whether or not "
        "the email is already registered (202), and an existing account is never changed. Limited to 5 registrations an hour "
        "per address (429).",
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

    @staticmethod
    @extend_schema(
        summary="List people",
        description="Any signed-in user gets active people with `userId`, `name` and `role`, to choose an owner or an assignee. "
        "An ADMIN also gets email, active state, last sign-in and dates, and sees inactive accounts (pending registrations are "
        "`filter_key=isActive&filter_value=false`). Sorted by name; `search_key` looks at the name (and, for an ADMIN, the "
        "email). `role` filters by role.",
        parameters=[*SwaggerPage.get_all_parameters(filter_keys=["role", "isActive (ADMIN)"]),
                    OpenApiParameter(name="role", required=False, type=OpenApiTypes.STR, enum=UserRole.values, location=OpenApiParameter.QUERY)],
        responses=SwaggerPage.response(description="A page of people", response=UserListResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetAllUsersSerializer).validate
    def get_all(request: Request) -> Response:
        return UserView().get_all_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Update an account",
        description="An ADMIN changes a person's name, role or active state (activating a registration included). Anyone may "
        "change their own name. Nobody changes their own role or deactivates themselves (409). Deactivating or changing a role "
        "ends the person's refresh tokens; a deactivated person is refused at once. The answer says how many companies they own "
        "and how many follow-ups are still assigned to them.",
        request=UpdateUserSerializer,
        responses=SwaggerPage.response(description="The account", response=UserUpdatedResponseSerializer),
    )
    @api_view(["PUT"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=UpdateUserSerializer).validate
    def update(request: Request) -> Response:
        return UserView().update_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Set someone's password (ADMIN)",
        description="For a person who cannot sign in. ADMIN only; the new password must pass the password rules and is never "
        "returned. Signs the person out of every session. Your own password is changed with `update_password` (409 here).",
        request=ResetPasswordSerializer,
        responses=SwaggerPage.response(description="Password reset", response=EnvelopeSerializer),
    )
    @api_view(["PUT"])
    @permission_classes([IsAdminRole])
    @SerializerValidations(serializer=ResetPasswordSerializer).validate
    def reset_password(request: Request) -> Response:
        return UserView().reset_password_extract(params=request.params)
