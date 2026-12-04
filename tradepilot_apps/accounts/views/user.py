import logging

from django.contrib.auth.hashers import make_password
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from rest_framework import status
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.response import Response

from tradepilot.constants import Constants
from tradepilot_apps.accounts.dataclasses.request.create.register import Register
from tradepilot_apps.accounts.dataclasses.request.create.user import CreateUser
from tradepilot_apps.accounts.dataclasses.request.update.password import ChangePassword
from tradepilot_apps.accounts.models import IssuedRefreshToken, User, UserRole
from tradepilot_apps.accounts.serializers.response.get.password_changed import PasswordChangedResponseSerializer
from tradepilot_apps.accounts.serializers.response.get.register import RegisterResponseSerializer
from tradepilot_apps.accounts.serializers.response.get.user_created import UserCreatedResponseSerializer
from tradepilot_apps.accounts.tokens import TrackedRefreshToken, token_pair_data
from tradepilot_apps.accounts.utils import AccountUtils
from tradepilot_apps.common.common import Common
from tradepilot_apps.common.exceptions import ConflictError, ValidationErrors
from tradepilot_apps.common.utils import Utils

logger = logging.getLogger(__name__)


class UserView:
    def __init__(self) -> None:
        self.data_create = "User created"
        self.data_password_changed = "Password changed"
        # The same text whether or not the email was already registered, so it cannot be used to find out
        # which people have accounts.
        self.data_register = (
            "Registration received. If this email was not already registered, an administrator must "
            "activate the account before it can sign in."
        )

    @Common(response_handler=UserCreatedResponseSerializer).exception_handler
    def create_extract(self, params: CreateUser) -> Response:
        with transaction.atomic():
            if User.objects.filter(email=params.email).exists():
                raise ConflictError(Constants.email_exists)
            user = User.objects.create_user(
                email=params.email, password=params.password, name=params.name, role=params.role
            )
        logger.info("User created: user_id=%s role=%s by user_id=%s", user.user_id, user.role, params.user_id)
        mapper = AccountUtils()
        row = User.get(user_id=user.user_id, values=mapper.db_columns)
        return Response(
            status=status.HTTP_201_CREATED,
            data=Utils.success_response_data(message=self.data_create, data=mapper.mapper([row])[0]),
        )

    @Common(response_handler=RegisterResponseSerializer).exception_handler
    def register_extract(self, params: Register) -> Response:
        # Hash first, always, so the response takes the same time for a new and for an existing email.
        password_hash = make_password(params.password)
        if not self._register(params, password_hash):
            logger.warning("Registration ignored: email already registered")
        return Response(status=status.HTTP_202_ACCEPTED, data=Utils.success_response_data(message=self.data_register))

    @Common(response_handler=PasswordChangedResponseSerializer).exception_handler
    def change_password_extract(self, params: ChangePassword) -> Response:
        user = User.get_active(params.user_id)
        if user is None:
            raise AuthenticationFailed(Constants.invalid_credentials)
        self._check_new_password(user, params)
        with transaction.atomic():
            user.set_password(params.new_password)
            user.save(update_fields=["password", "updated_at"])
            # Sign out every session; this one gets a fresh pair below. Access tokens issued before
            # the change stop working at once (CHECK_REVOKE_TOKEN).
            revoked = IssuedRefreshToken.revoke_all_for_user(user.user_id)
            token = TrackedRefreshToken.for_user(user)
        logger.info("Password changed for user_id=%s, %s refresh token(s) revoked", user.user_id, revoked)
        return Response(
            status=status.HTTP_200_OK,
            data=Utils.success_response_data(message=self.data_password_changed, data=token_pair_data(token)),
        )

    @staticmethod
    def _register(params: Register, password_hash: str) -> bool:
        """Creates an inactive SALES account. The requested role is only noted in the log: the ADMIN who activates the
        account chooses the real one. Never touches an existing account."""
        try:
            with transaction.atomic():
                if User.objects.filter(email=params.email).exists():
                    return False
                user = User.objects.create(
                    email=params.email, name=params.name, role=UserRole.SALES, password=password_hash, is_active=False
                )
        except IntegrityError:  # another request registered the same email a moment earlier
            return False
        logger.info("Registration received: user_id=%s requested_role=%s", user.user_id, params.role)
        return True

    @staticmethod
    def _check_new_password(user: User, params: ChangePassword) -> None:
        if not user.check_password(params.current_password):
            logger.warning("Password change refused: wrong current password for user_id=%s", user.user_id)
            raise ValidationErrors([{"current_password": [Constants.password_incorrect]}])
        if user.check_password(params.new_password):
            raise ValidationErrors([{"new_password": [Constants.password_unchanged]}])
        try:
            validate_password(params.new_password, user)
        except DjangoValidationError as error:
            raise ValidationErrors([{"new_password": list(error.messages)}]) from error
