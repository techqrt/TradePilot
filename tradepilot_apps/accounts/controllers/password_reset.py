from drf_spectacular.utils import extend_schema
from rest_framework.decorators import api_view, authentication_classes, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response

from tradepilot_apps.accounts.serializers.request.create.password_reset import ForgotPasswordSerializer, ResetPasswordWithLinkSerializer
from tradepilot_apps.accounts.throttles import ForgotPasswordEmailThrottle, ForgotPasswordIpThrottle, ResetPasswordIpThrottle
from tradepilot_apps.accounts.views.password_reset import PasswordResetView
from tradepilot_apps.common.serializer_validations import SerializerValidations
from tradepilot_apps.common.serializers.response import EnvelopeSerializer
from tradepilot_apps.common.swagger import SwaggerPage


class PasswordResetViewController:
    @staticmethod
    @extend_schema(
        summary="Ask for a password reset link",
        description="Open to anyone. If an active account uses this email, it is sent a link to the frontend page "
        "(`PASSWORD_RESET_URL?uid=...&token=...`) that works once and for `PASSWORD_RESET_MINUTES` (default 60). The answer is "
        "the same (202) whether or not the email has an account, and also when email is not set up on the server. Limited to "
        "5 requests an hour per address and 3 an hour per email (429).",
        request=ForgotPasswordSerializer,
        responses=SwaggerPage.response(description="Request received", success=202, response=EnvelopeSerializer, throttled=True),
    )
    @api_view(["POST"])
    @authentication_classes([])
    @permission_classes([AllowAny])
    @throttle_classes([ForgotPasswordIpThrottle, ForgotPasswordEmailThrottle])
    @SerializerValidations(serializer=ForgotPasswordSerializer).validate
    def forgot(request: Request) -> Response:
        return PasswordResetView().forgot_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Set a new password with a reset link",
        description="Open to anyone holding a link from `auth/password/forgot/`: send its `uid` and `token` with the new "
        "password, which must pass the password rules. A wrong, used or expired link (or a deactivated account) gets one "
        "message (400). On success every session of the account ends; the person signs in again. Limited to 10 tries an hour "
        "per address (429).",
        request=ResetPasswordWithLinkSerializer,
        responses=SwaggerPage.response(description="Password reset", response=EnvelopeSerializer, throttled=True),
    )
    @api_view(["POST"])
    @authentication_classes([])
    @permission_classes([AllowAny])
    @throttle_classes([ResetPasswordIpThrottle])
    @SerializerValidations(serializer=ResetPasswordWithLinkSerializer).validate
    def reset(request: Request) -> Response:
        return PasswordResetView().reset_extract(params=request.params)
