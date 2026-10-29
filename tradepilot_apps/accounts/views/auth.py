import logging

from django.contrib.auth import authenticate
from django.db import transaction
from rest_framework import status
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.response import Response
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.settings import api_settings as jwt_settings

from tradepilot.constants import Constants
from tradepilot_apps.accounts.dataclasses.request.create.login import Login
from tradepilot_apps.accounts.dataclasses.request.create.refresh import Refresh
from tradepilot_apps.accounts.dataclasses.request.delete.logout import Logout
from tradepilot_apps.accounts.models import User
from tradepilot_apps.accounts.serializers.response.get.login import LoginResponseSerializer
from tradepilot_apps.accounts.serializers.response.get.logout import LogoutResponseSerializer
from tradepilot_apps.accounts.serializers.response.get.me import MeResponseSerializer
from tradepilot_apps.accounts.serializers.response.get.refresh import RefreshResponseSerializer
from tradepilot_apps.accounts.tokens import TrackedRefreshToken
from tradepilot_apps.accounts.utils import AccountUtils
from tradepilot_apps.common.common import Common
from tradepilot_apps.common.dataclasses.get import Get
from tradepilot_apps.common.exceptions import ForbiddenError
from tradepilot_apps.common.utils import Utils

logger = logging.getLogger(__name__)


class AuthView:
    def __init__(self) -> None:
        self.data_login = "Login successful"
        self.data_refresh = "Token refreshed"
        self.data_logout = "Logged out"
        self.data_me = "User fetched"

    @Common(response_handler=LoginResponseSerializer).exception_handler
    def login_extract(self, params: Login) -> Response:
        # One generic failure for unknown email, wrong password and inactive user: no account hints.
        user = authenticate(email=params.email, password=params.password)
        if user is None:
            logger.warning("Login failed")
            raise AuthenticationFailed(Constants.invalid_credentials)
        with transaction.atomic():
            user.record_login()
            token = TrackedRefreshToken.for_user(user)
        logger.info("Login succeeded for user_id=%s", user.user_id)
        data = {**self._token_data(token), "user": self._user_data(user.user_id)}
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_login, data=data))

    @Common(response_handler=RefreshResponseSerializer).exception_handler
    def refresh_extract(self, params: Refresh) -> Response:
        with transaction.atomic():
            old_token = self._open_refresh_token(params.refresh)
            user = User.get_active(old_token.user_id)
            # The refresh token is single use. If revoking fails, someone already used it.
            if user is None or not old_token.revoke():
                logger.warning("Refresh token rejected: inactive user or token already used")
                raise AuthenticationFailed(Constants.invalid_refresh_token)
            new_token = TrackedRefreshToken.for_user(user)
        return Response(
            status=status.HTTP_200_OK,
            data=Utils.success_response_data(message=self.data_refresh, data=self._token_data(new_token)),
        )

    @Common(response_handler=LogoutResponseSerializer).exception_handler
    def logout_extract(self, params: Logout) -> Response:
        token = self._open_refresh_token(params.refresh)
        if token.user_id != params.user_id:
            logger.warning("Logout refused: refresh token belongs to another user")
            raise ForbiddenError(Constants.forbidden_access)
        token.revoke()
        logger.info("Logout for user_id=%s", params.user_id)
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_logout))

    @Common(response_handler=MeResponseSerializer).exception_handler
    def me_extract(self, params: Get) -> Response:
        mapper = AccountUtils(columns_required=params.values_list)
        row = User.get(user_id=params.user_id, values=mapper.db_columns)
        if row is None:
            raise AuthenticationFailed(Constants.invalid_credentials)
        return Response(
            status=status.HTTP_200_OK,
            data=Utils.success_response_data(message=self.data_me, data=mapper.mapper([row])[0]),
        )

    @staticmethod
    def _open_refresh_token(raw_token: str) -> TrackedRefreshToken:
        try:
            return TrackedRefreshToken(raw_token)
        except TokenError as error:
            logger.warning("Refresh token rejected: %s", type(error).__name__)
            raise AuthenticationFailed(Constants.invalid_refresh_token) from error

    @staticmethod
    def _token_data(token: TrackedRefreshToken) -> dict:
        return {
            "tokenType": jwt_settings.AUTH_HEADER_TYPES[0],
            "accessToken": str(token.access_token),
            "refreshToken": str(token),
            "expiresIn": int(jwt_settings.ACCESS_TOKEN_LIFETIME.total_seconds()),
        }

    @staticmethod
    def _user_data(user_id: int) -> dict:
        mapper = AccountUtils()
        return mapper.mapper([User.get(user_id=user_id, values=mapper.db_columns)])[0]
