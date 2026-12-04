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
from tradepilot_apps.accounts.dataclasses.request.get.user import GetAllUsers
from tradepilot_apps.accounts.dataclasses.request.update.password import ChangePassword
from tradepilot_apps.accounts.dataclasses.request.update.user import ResetPassword, UpdateUser
from tradepilot_apps.accounts.models import IssuedRefreshToken, User, UserRole
from tradepilot_apps.accounts.serializers.response.get.password_changed import PasswordChangedResponseSerializer
from tradepilot_apps.accounts.serializers.response.get.register import RegisterResponseSerializer
from tradepilot_apps.accounts.serializers.response.get.user_created import UserCreatedResponseSerializer
from tradepilot_apps.accounts.serializers.response.get.user_updated import UserUpdatedResponseSerializer
from tradepilot_apps.accounts.serializers.response.get_all.user import UserListResponseSerializer
from tradepilot_apps.accounts.tokens import TrackedRefreshToken, token_pair_data
from tradepilot_apps.accounts.utils import AccountUtils, UserDirectoryUtils
from tradepilot_apps.common.common import Common
from tradepilot_apps.common.exceptions import ConflictError, ForbiddenError, NotFoundError, ValidationErrors
from tradepilot_apps.common.pagination import page_of
from tradepilot_apps.common.serializers.response import EnvelopeSerializer
from tradepilot_apps.common.utils import Utils
from tradepilot_apps.companies.models import Company
from tradepilot_apps.notes_actions.models import Action

logger = logging.getLogger(__name__)


class UserView:
    def __init__(self) -> None:
        self.data_create = "User created"
        self.data_password_changed = "Password changed"
        self.data_get_all = "Users fetched"
        self.data_update = "User updated"
        self.data_password_reset = "Password reset"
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

    @Common(response_handler=UserListResponseSerializer).exception_handler
    def get_all_extract(self, params: GetAllUsers) -> Response:
        full_view = self._actor(params.user_id).role == UserRole.ADMIN
        mapper = (AccountUtils if full_view else UserDirectoryUtils)(columns_required=params.values_list)
        rows = User.get_all(
            values=mapper.db_columns, ordering=mapper.ordering_for(params.sort_by, params.is_descending),
            filter_key=mapper.filter_column_for(params.filter_key), filter_value=params.filter_value, search_key=params.search_key,
            from_date=params.from_date, to_date=params.to_date, named_filters=params.named_filters, full_view=full_view,
        )
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_get_all, data=page_of(rows, mapper, params)))

    @Common(response_handler=UserUpdatedResponseSerializer).exception_handler
    def update_extract(self, params: UpdateUser) -> Response:
        fields = params.fields
        with transaction.atomic():
            actor = self._actor(params.user_id)
            own = params.target_user_id == actor.user_id
            if actor.role != UserRole.ADMIN and not (own and set(fields) <= {"name"}):
                raise ForbiddenError(Constants.only_own_name)
            target = self._target(params.target_user_id)
            role_changed = "role" in fields and fields["role"] != target.role
            deactivated = fields.get("is_active") is False and target.is_active
            if own and (role_changed or deactivated):  # so there is always an ADMIN left
                raise ConflictError(Constants.own_role_or_active)
            for name, value in fields.items():
                setattr(target, name, value)
            target.save(update_fields=[*fields, "updated_at"])
            if role_changed or deactivated:
                IssuedRefreshToken.revoke_all_for_user(target.user_id)
        logger.info("User updated: user_id=%s fields=%s by user_id=%s", target.user_id, sorted(fields), params.user_id)
        mapper = AccountUtils()
        row = mapper.mapper([User.objects.filter(pk=target.pk).values(*mapper.db_columns).first()])[0]
        row["ownedCompanies"] = Company.objects.filter(owner_id=target.pk, is_active=True).count()
        row["openFollowUps"] = Action.count_live_for_assignee(target.pk)
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_update, data=row))

    @Common(response_handler=EnvelopeSerializer).exception_handler
    def reset_password_extract(self, params: ResetPassword) -> Response:
        with transaction.atomic():
            if params.target_user_id == params.user_id:
                raise ConflictError(Constants.use_change_password)
            target = self._target(params.target_user_id)
            try:
                validate_password(params.new_password, target)
            except DjangoValidationError as error:
                raise ValidationErrors([{"new_password": list(error.messages)}]) from error
            target.set_password(params.new_password)
            target.save(update_fields=["password", "updated_at"])
            # Every session of that person ends: refresh tokens here, access tokens by CHECK_REVOKE_TOKEN.
            IssuedRefreshToken.revoke_all_for_user(target.user_id)
        logger.info("Password reset for user_id=%s by user_id=%s", target.user_id, params.user_id)
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_password_reset))

    @staticmethod
    def _actor(user_id: int) -> User:
        actor = User.get_active(user_id)
        if actor is None:
            raise AuthenticationFailed(Constants.invalid_credentials)
        return actor

    @staticmethod
    def _target(user_id: int) -> User:
        """Any account, active or not: an ADMIN activates pending registrations here."""
        target = User.objects.filter(pk=user_id).first()
        if target is None:
            raise NotFoundError(Constants.user_not_found)
        return target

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
