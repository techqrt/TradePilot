from datetime import datetime, timezone

from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.settings import api_settings
from rest_framework_simplejwt.tokens import RefreshToken

from tradepilot_apps.accounts.models import IssuedRefreshToken


class TrackedRefreshToken(RefreshToken):
    """A refresh token that is valid only while its id is recorded and not revoked.

    Each token is single use: the refresh flow revokes the old one and issues a new one.
    """

    @classmethod
    def for_user(cls, user) -> "TrackedRefreshToken":
        token = super().for_user(user)
        IssuedRefreshToken.create(
            user=user,
            jti=token[api_settings.JTI_CLAIM],
            expires_at=datetime.fromtimestamp(token["exp"], tz=timezone.utc),
        )
        return token

    def verify(self) -> None:
        super().verify()
        if not IssuedRefreshToken.is_usable(self[api_settings.JTI_CLAIM]):
            raise TokenError("Token is revoked or unknown")

    def revoke(self) -> bool:
        return IssuedRefreshToken.revoke(self[api_settings.JTI_CLAIM])

    @property
    def user_id(self) -> int:
        return int(self[api_settings.USER_ID_CLAIM])


def token_pair_data(token: TrackedRefreshToken) -> dict:
    """The token part of a login, refresh or password-change response."""
    return {
        "tokenType": api_settings.AUTH_HEADER_TYPES[0],
        "accessToken": str(token.access_token),
        "refreshToken": str(token),
        "expiresIn": int(api_settings.ACCESS_TOKEN_LIFETIME.total_seconds()),
    }
