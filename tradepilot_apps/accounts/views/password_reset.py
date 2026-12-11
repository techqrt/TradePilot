import logging

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.mail import send_mail
from django.db import transaction
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from rest_framework import status
from rest_framework.response import Response

from tradepilot.constants import Constants
from tradepilot_apps.accounts.dataclasses.request.create.password_reset import ForgotPassword, ResetPasswordWithLink
from tradepilot_apps.accounts.models import IssuedRefreshToken, User
from tradepilot_apps.common.common import Common
from tradepilot_apps.common.exceptions import ValidationErrors
from tradepilot_apps.common.serializers.response import EnvelopeSerializer
from tradepilot_apps.common.utils import Utils

logger = logging.getLogger(__name__)

SUBJECT = "Reset your TradePilot password"
BODY = """Hello {name},

Someone asked to reset the password of your TradePilot account. To choose a new password, open this link within {minutes} minutes:

{link}

The link works once. If you did not ask for this, ignore this email: your password stays the same.

TradePilot
"""


class PasswordResetView:
    """Forgotten password by email. Neither the email, the token nor the link is ever logged."""

    def __init__(self) -> None:
        # The same text whether or not the email has an account, so it cannot be used to find out who has one.
        self.data_forgot = "If an active account uses this email, a link to reset its password has been sent."
        self.data_reset = "Password reset. Sign in with the new password."

    @Common(response_handler=EnvelopeSerializer).exception_handler
    def forgot_extract(self, params: ForgotPassword) -> Response:
        user = User.objects.filter(email=params.email, is_active=True).first()
        if user is None:
            logger.info("Password reset requested: no active account")
        elif not (settings.EMAIL_READY and settings.PASSWORD_RESET_URL):
            logger.warning("Password reset requested for user_id=%s but email is not set up (EMAIL_HOST, PASSWORD_RESET_URL)", user.user_id)
        else:
            self._send_link(user)
        return Response(status=status.HTTP_202_ACCEPTED, data=Utils.success_response_data(message=self.data_forgot))

    @Common(response_handler=EnvelopeSerializer).exception_handler
    def reset_extract(self, params: ResetPasswordWithLink) -> Response:
        with transaction.atomic():
            user = self._user_for_link(params.uid, params.token)
            try:
                validate_password(params.new_password, user)
            except DjangoValidationError as error:
                raise ValidationErrors([{"new_password": list(error.messages)}]) from error
            user.set_password(params.new_password)  # a new password hash also makes this link unusable
            user.save(update_fields=["password", "updated_at"])
            # Every session ends: refresh tokens here, access tokens by CHECK_REVOKE_TOKEN.
            revoked = IssuedRefreshToken.revoke_all_for_user(user.user_id)
        logger.info("Password reset by link for user_id=%s, %s refresh token(s) revoked", user.user_id, revoked)
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_reset))

    @staticmethod
    def _send_link(user: User) -> None:
        uid = urlsafe_base64_encode(force_bytes(user.pk))
        token = default_token_generator.make_token(user)
        joiner = "&" if "?" in settings.PASSWORD_RESET_URL else "?"
        link = f"{settings.PASSWORD_RESET_URL}{joiner}uid={uid}&token={token}"
        body = BODY.format(name=user.name, minutes=settings.PASSWORD_RESET_TIMEOUT // 60, link=link)
        try:
            send_mail(SUBJECT, body, None, [user.email], fail_silently=False)
        except Exception as error:  # the answer stays the same; only the kind of failure is logged, never the address
            logger.error("Password reset email for user_id=%s could not be sent: %s", user.user_id, type(error).__name__)
            return
        logger.info("Password reset email sent to user_id=%s", user.user_id)

    @staticmethod
    def _user_for_link(uid: str, token: str) -> User:
        """The active user the link was made for, or one generic 400 (wrong, used, expired or tampered link)."""
        try:
            user_id = int(force_str(urlsafe_base64_decode(uid)))
        except (TypeError, ValueError, OverflowError):
            user_id = None
        user = User.objects.filter(pk=user_id, is_active=True).first() if user_id else None
        if user is None or not default_token_generator.check_token(user, token):
            logger.warning("Password reset refused: invalid or expired link")
            raise ValidationErrors([{"token": [Constants.reset_link_invalid]}], message=Constants.reset_link_invalid)
        return user
