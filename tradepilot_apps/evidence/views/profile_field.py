import logging

from rest_framework import status
from rest_framework.response import Response

from tradepilot.constants import Constants
from tradepilot_apps.accounts.models import User
from tradepilot_apps.common.common import Common
from tradepilot_apps.common.exceptions import BusinessRuleError, ForbiddenError, NotFoundError
from tradepilot_apps.common.utils import Utils
from tradepilot_apps.companies.access import assert_can_edit
from tradepilot_apps.companies.models import Company
from tradepilot_apps.dictionary.models import FieldDefinition, OwnerType
from tradepilot_apps.evidence.dataclasses.request.update.profile_field import ClearProfileField, UpdateProfileField
from tradepilot_apps.evidence.serializers.response.get.profile_field import ProfileFieldResponseSerializer
from tradepilot_apps.evidence.services.guards import COLUMN_BACKED_KEYS
from tradepilot_apps.evidence.services.profile_read import ProfileRead
from tradepilot_apps.evidence.services.profile_service import ProfileService
from tradepilot_apps.evidence.services.sales_rules import check_sales_value

logger = logging.getLogger(__name__)


class ProfileFieldView:
    """People write the sales-owned fields (pipeline stage, value, PO status ...). Every write goes through
    ProfileService: it becomes a USER_PROVIDED claim attributed to the person, earlier claims stay as history.
    The value is business data: it is validated, never logged."""

    def __init__(self) -> None:
        self.data_update = "Field updated"
        self.data_clear = "Field cleared"

    @Common(response_handler=ProfileFieldResponseSerializer).exception_handler
    def update_extract(self, params: UpdateProfileField) -> Response:
        company, definition, person = self._prepare(params.company_id, params.field_key, params.user_id)
        ProfileService.set_value(company, definition, check_sales_value(definition.field_key, params.value), actor=person)
        logger.info("Profile field set: company_id=%s field=%s by user_id=%s", company.company_id, definition.field_key, person.user_id)
        return self._answer(self.data_update, company.company_id, definition.field_key)

    @Common(response_handler=ProfileFieldResponseSerializer).exception_handler
    def clear_extract(self, params: ClearProfileField) -> Response:
        company, definition, person = self._prepare(params.company_id, params.field_key, params.user_id)
        if ProfileRead.field_for_company(company.company_id, definition.field_key)["value"] is None:
            raise BusinessRuleError(Constants.nothing_to_clear)
        ProfileService.clear_value(company, definition, person)
        logger.info("Profile field cleared: company_id=%s field=%s by user_id=%s", company.company_id, definition.field_key, person.user_id)
        return self._answer(self.data_clear, company.company_id, definition.field_key)

    @staticmethod
    def _prepare(company_id: int, field_key: str, user_id: int | None):
        """Who may write what, in this order: the company must exist, the person must be allowed to change it,
        the field must exist and be a sales field a person can fill. The value is checked by ProfileService."""
        company = Company.get_active(company_id)
        assert_can_edit(user_id, company.created_by_id, company.owner_id)
        definition = FieldDefinition.get_live(field_key.strip())
        if definition is None:
            raise NotFoundError("Field not found")
        if definition.field_key in COLUMN_BACKED_KEYS:
            raise BusinessRuleError(Constants.sales_owner_is_company_owner)
        if definition.owner_type != OwnerType.SALES:
            raise ForbiddenError(Constants.sales_fields_only)
        return company, definition, User.get_active(user_id)

    @staticmethod
    def _answer(message: str, company_id: int, field_key: str) -> Response:
        return Response(
            status=status.HTTP_200_OK,
            data=Utils.success_response_data(message=message, data=ProfileRead.field_for_company(company_id, field_key)),
        )
