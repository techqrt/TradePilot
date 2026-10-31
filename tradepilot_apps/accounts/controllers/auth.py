from drf_spectacular.utils import extend_schema
from rest_framework.decorators import api_view, authentication_classes, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from tradepilot_apps.accounts.serializers.request.create.login import LoginSerializer
from tradepilot_apps.accounts.serializers.request.create.refresh import RefreshSerializer
from tradepilot_apps.accounts.serializers.request.delete.logout import LogoutSerializer
from tradepilot_apps.accounts.serializers.response.get.login import LoginResponseSerializer
from tradepilot_apps.accounts.serializers.response.get.logout import LogoutResponseSerializer
from tradepilot_apps.accounts.serializers.response.get.me import MeResponseSerializer
from tradepilot_apps.accounts.serializers.response.get.refresh import RefreshResponseSerializer
from tradepilot_apps.accounts.throttles import LoginEmailThrottle, LoginIpThrottle
from tradepilot_apps.accounts.views.auth import AuthView
from tradepilot_apps.common.serializer_validations import SerializerValidations
from tradepilot_apps.common.serializers.request.get import GetSerializer
from tradepilot_apps.common.swagger import SwaggerPage


class AuthViewController:
    @staticmethod
    @extend_schema(
        summary="Sign in with email and password",
        description="Sign in with email and password. Returns a short-lived access token and a single-use refresh "
        "token. Wrong credentials, unknown emails and inactive accounts all return the same 401. "
        "Throttled per address and per account (429).",
        request=LoginSerializer,
        responses=SwaggerPage.response(description="Tokens and the signed-in user", response=LoginResponseSerializer, throttled=True),
    )
    @api_view(["POST"])
    @authentication_classes([])
    @permission_classes([AllowAny])
    @throttle_classes([LoginIpThrottle, LoginEmailThrottle])
    @SerializerValidations(serializer=LoginSerializer).validate
    def login(request: Request) -> Response:
        return AuthView().login_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Exchange a refresh token for a new token pair",
        description="Exchange a refresh token for a new access token and a new refresh token. Each refresh token "
        "can be used once; the old one is revoked.",
        request=RefreshSerializer,
        responses=SwaggerPage.response(description="New token pair", response=RefreshResponseSerializer),
    )
    @api_view(["POST"])
    @authentication_classes([])
    @permission_classes([AllowAny])
    @SerializerValidations(serializer=RefreshSerializer).validate
    def refresh(request: Request) -> Response:
        return AuthView().refresh_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Revoke a refresh token",
        description="Revoke a refresh token of the signed-in user. The access token stays valid until it expires.",
        request=LogoutSerializer,
        responses=SwaggerPage.response(description="Refresh token revoked", response=LogoutResponseSerializer),
    )
    @api_view(["POST"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=LogoutSerializer).validate
    def logout(request: Request) -> Response:
        return AuthView().logout_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Get the signed-in user",
        description="The signed-in user.",
        parameters=SwaggerPage.get_parameters(),
        responses=SwaggerPage.response(description="Current user", response=MeResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetSerializer).validate
    def me(request: Request) -> Response:
        return AuthView().me_extract(params=request.params)
