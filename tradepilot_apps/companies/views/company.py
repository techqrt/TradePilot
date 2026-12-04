import logging

from django.db import transaction
from rest_framework import status
from rest_framework.response import Response

from tradepilot.constants import Constants
from tradepilot_apps.accounts.models import User
from tradepilot_apps.common.common import Common
from tradepilot_apps.common.exceptions import NotFoundError, ValidationErrors
from tradepilot_apps.common.pagination import page_of
from tradepilot_apps.common.utils import Utils
from tradepilot_apps.companies.access import assert_can_edit
from tradepilot_apps.companies.dataclasses.request.create.company import CreateCompany
from tradepilot_apps.companies.dataclasses.request.delete.company import DeleteCompany
from tradepilot_apps.companies.dataclasses.request.get.company import GetAllCompanies, GetCompany
from tradepilot_apps.companies.dataclasses.request.update.company import UpdateCompany
from tradepilot_apps.companies.dataclasses.request.update.company_restore import RestoreCompany
from tradepilot_apps.companies.models import Company, Contact
from tradepilot_apps.companies.serializers.response.get.company import CompanyResponseSerializer
from tradepilot_apps.companies.serializers.response.get.company_deleted import CompanyDeletedResponseSerializer
from tradepilot_apps.companies.serializers.response.get_all.company import CompanyListResponseSerializer
from tradepilot_apps.companies.utils import CompanyUtils
from tradepilot_apps.notes_actions.models import Action
from tradepilot_apps.research.services.trigger import ResearchTrigger

logger = logging.getLogger(__name__)


class CompanyView:
    """Logs ids only, never the company's name or domain."""

    def __init__(self) -> None:
        self.data_create = "Company created"
        self.data_update = "Company updated"
        self.data_delete = "Company deleted"
        self.data_restore = "Company restored"
        self.data_get = "Company fetched"
        self.data_get_all = "Companies fetched"
        self.data_no_match = "Company not found"

    @Common(response_handler=CompanyResponseSerializer).exception_handler
    def create_extract(self, params: CreateCompany) -> Response:
        fields = params.optional_fields
        self._check_owner(fields.get("owner_id"))
        with transaction.atomic():
            company = Company.create(params.display_name, params.user_id, **fields)
        logger.info("Company created: company_id=%s by user_id=%s", company.company_id, params.user_id)
        ResearchTrigger.company_created(company.company_id, params.user_id)  # never raises, never waits
        return Response(
            status=status.HTTP_201_CREATED,
            data=Utils.success_response_data(message=self.data_create, data=self._row(company.company_id)),
        )

    @Common(response_handler=CompanyResponseSerializer).exception_handler
    def update_extract(self, params: UpdateCompany) -> Response:
        current = Company.get(params.company_id, ["created_by_id", "owner_id"])
        if current is None:
            raise NotFoundError(self.data_no_match)
        assert_can_edit(params.user_id, current["created_by_id"], current["owner_id"])
        self._check_owner(params.fields.get("owner_id"))
        with transaction.atomic():
            Company.update(params.company_id, params.fields)
        logger.info(
            "Company updated: company_id=%s fields=%s by user_id=%s", params.company_id, sorted(params.fields), params.user_id
        )
        return Response(
            status=status.HTTP_200_OK,
            data=Utils.success_response_data(message=self.data_update, data=self._row(params.company_id)),
        )

    @Common(response_handler=CompanyDeletedResponseSerializer).exception_handler
    def delete_extract(self, params: DeleteCompany) -> Response:
        with transaction.atomic():
            contacts = Contact.objects.filter(company_id=params.company_id, is_active=True)
            hidden = {
                "hiddenContacts": contacts.count(), "hiddenDoNotContact": contacts.filter(do_not_contact=True).count(),
                "hiddenFollowUps": Action.objects.filter(company_id=params.company_id, is_active=True).count(),
            }
            Company.remove(params.company_id)
        logger.info("Company deactivated: company_id=%s by user_id=%s", params.company_id, params.user_id)
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_delete, data=hidden))

    @Common(response_handler=CompanyResponseSerializer).exception_handler
    def restore_extract(self, params: RestoreCompany) -> Response:
        with transaction.atomic():
            Company.restore(params.company_id)
        logger.info("Company restored: company_id=%s by user_id=%s", params.company_id, params.user_id)
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_restore, data=self._row(params.company_id)))

    @Common(response_handler=CompanyResponseSerializer).exception_handler
    def get_extract(self, params: GetCompany) -> Response:
        mapper = CompanyUtils(columns_required=params.values_list)
        row = Company.get(params.company_id, mapper.db_columns)
        if row is None:
            raise NotFoundError(self.data_no_match)
        return Response(
            status=status.HTTP_200_OK,
            data=Utils.success_response_data(message=self.data_get, data=mapper.mapper([row])[0]),
        )

    @Common(response_handler=CompanyListResponseSerializer).exception_handler
    def get_all_extract(self, params: GetAllCompanies) -> Response:
        mapper = CompanyUtils(columns_required=params.values_list)
        rows = Company.get_all(
            values=mapper.db_columns,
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
    def _row(company_id: int) -> dict:
        mapper = CompanyUtils()
        return mapper.mapper([Company.get(company_id, mapper.db_columns)])[0]

    @staticmethod
    def _check_owner(owner_id: int | None) -> None:
        """A sales owner must be an existing, active user (null means 'no owner')."""
        if owner_id is not None and User.get_active(owner_id) is None:
            raise ValidationErrors([{"owner_id": [Constants.owner_not_found]}])
