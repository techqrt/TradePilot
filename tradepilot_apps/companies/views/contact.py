import logging

from django.db import transaction
from rest_framework import status
from rest_framework.response import Response

from tradepilot.constants import Constants
from tradepilot_apps.accounts.models import User
from tradepilot_apps.accounts.permissions import MANAGER_ROLES
from tradepilot_apps.common.common import Common
from tradepilot_apps.common.exceptions import ConflictError, ForbiddenError, NotFoundError
from tradepilot_apps.common.model_helpers import assert_unchanged
from tradepilot_apps.common.pagination import page_of
from tradepilot_apps.common.serializers.response import EnvelopeSerializer
from tradepilot_apps.common.utils import Utils
from tradepilot_apps.companies.access import assert_can_edit
from tradepilot_apps.companies.dataclasses.request.create.contact import CreateContact
from tradepilot_apps.companies.dataclasses.request.delete.contact import DeleteContact
from tradepilot_apps.companies.dataclasses.request.get.contact import GetAllContacts, GetContact
from tradepilot_apps.companies.dataclasses.request.update.contact import UpdateContact
from tradepilot_apps.companies.dataclasses.request.update.contact_verify import VerifyContact
from tradepilot_apps.companies.models import Company, Contact
from tradepilot_apps.companies.services.contact_verification import ContactVerification
from tradepilot_apps.companies.serializers.response.get.contact import ContactResponseSerializer
from tradepilot_apps.companies.serializers.response.get_all.contact import ContactListResponseSerializer
from tradepilot_apps.companies.utils import ContactUtils
from tradepilot_apps.notes_actions.models import Action

logger = logging.getLogger(__name__)


class ContactView:
    """A contact is personal data. This class logs ids only: never a name, email, phone or LinkedIn address."""

    def __init__(self) -> None:
        self.data_create = "Contact created"
        self.data_update = "Contact updated"
        self.data_delete = "Contact deleted"
        self.data_verify = "Contact verified"
        self.data_get = "Contact fetched"
        self.data_get_all = "Contacts fetched"
        self.data_no_match = "Contact not found"

    @Common(response_handler=ContactResponseSerializer).exception_handler
    def create_extract(self, params: CreateContact) -> Response:
        fields = params.optional_fields
        with transaction.atomic():
            if Contact.email_in_use(params.company_id, fields.get("email")):
                raise ConflictError(Constants.contact_email_exists)
            contact = Contact.create(params.company_id, params.full_name, params.user_id, **fields)
        logger.info(
            "Contact created: contact_id=%s company_id=%s by user_id=%s", contact.contact_id, params.company_id, params.user_id
        )
        return Response(
            status=status.HTTP_201_CREATED,
            data=Utils.success_response_data(message=self.data_create, data=self._row(contact.contact_id)),
        )

    @Common(response_handler=ContactResponseSerializer).exception_handler
    def update_extract(self, params: UpdateContact) -> Response:
        with transaction.atomic():
            current = Contact.get(params.contact_id, ["company_id", "created_by_id", "company__owner_id"])
            if current is None:
                raise NotFoundError(self.data_no_match)
            assert_can_edit(params.user_id, current["created_by_id"], current["company__owner_id"])
            assert_unchanged(Contact.objects.get(pk=params.contact_id), params.expected_updated_at)
            if Contact.email_in_use(current["company_id"], params.fields.get("email"), exclude_id=params.contact_id):
                raise ConflictError(Constants.contact_email_exists)
            Contact.update(params.contact_id, params.fields)
        logger.info(
            "Contact updated: contact_id=%s fields=%s by user_id=%s", params.contact_id, sorted(params.fields), params.user_id
        )
        return Response(
            status=status.HTTP_200_OK,
            data=Utils.success_response_data(message=self.data_update, data=self._row(params.contact_id)),
        )

    @Common(response_handler=ContactResponseSerializer).exception_handler
    def verify_extract(self, params: VerifyContact) -> Response:
        with transaction.atomic():
            ContactVerification.verify(params.contact_id)
        logger.info("Contact verified: contact_id=%s by user_id=%s", params.contact_id, params.user_id)
        return Response(
            status=status.HTTP_200_OK,
            data=Utils.success_response_data(message=self.data_verify, data=self._row(params.contact_id)),
        )

    @Common(response_handler=EnvelopeSerializer).exception_handler
    def delete_extract(self, params: DeleteContact) -> Response:
        """Only the person who added the contact, a manager or an admin can remove it."""
        row = Contact.get(params.contact_id, ["created_by_id"])
        if row is None:
            raise NotFoundError(self.data_no_match)
        user = User.get_active(params.user_id)
        if user is None or not (user.user_id == row["created_by_id"] or user.role in MANAGER_ROLES):
            raise ForbiddenError(Constants.only_manager_or_creator)
        with transaction.atomic():
            if Action.has_live_for_contact(params.contact_id):
                raise ConflictError(Constants.contact_has_follow_ups)
            Contact.remove(params.contact_id)
        logger.info("Contact deactivated: contact_id=%s by user_id=%s", params.contact_id, params.user_id)
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_delete))

    @Common(response_handler=ContactResponseSerializer).exception_handler
    def get_extract(self, params: GetContact) -> Response:
        mapper = ContactUtils(columns_required=params.values_list)
        row = Contact.get(params.contact_id, mapper.db_columns)
        if row is None:
            raise NotFoundError(self.data_no_match)
        return Response(
            status=status.HTTP_200_OK,
            data=Utils.success_response_data(message=self.data_get, data=mapper.mapper([row])[0]),
        )

    @Common(response_handler=ContactListResponseSerializer).exception_handler
    def get_all_extract(self, params: GetAllContacts) -> Response:
        mapper = ContactUtils(columns_required=params.values_list)
        if params.company_id is not None and Company.get(params.company_id, ["company_id"]) is None:
            raise NotFoundError("Company not found")
        rows = Contact.get_all(
            values=mapper.db_columns,
            company_id=params.company_id,
            ordering=mapper.ordering_for(params.sort_by, params.is_descending),
            filter_key=mapper.filter_column_for(params.filter_key),
            filter_value=params.filter_value,
            search_key=params.search_key,
            from_date=params.from_date,
            to_date=params.to_date,
            named_filters=params.named_filters,
        )
        return Response(
            status=status.HTTP_200_OK,
            data=Utils.success_response_data(message=self.data_get_all, data=page_of(rows, mapper, params)),
        )

    @staticmethod
    def _row(contact_id: int) -> dict:
        mapper = ContactUtils()
        return mapper.mapper([Contact.get(contact_id, mapper.db_columns)])[0]
