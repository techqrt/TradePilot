import logging

from rest_framework import status
from rest_framework.response import Response

from tradepilot.constants import Constants
from tradepilot_apps.accounts.models import User
from tradepilot_apps.accounts.permissions import MANAGER_ROLES
from tradepilot_apps.common.common import Common
from tradepilot_apps.common.exceptions import BusinessRuleError, ForbiddenError, NotFoundError
from tradepilot_apps.common.pagination import page_of
from tradepilot_apps.common.utils import Utils
from tradepilot_apps.companies.access import assert_can_edit
from tradepilot_apps.companies.models import Company
from tradepilot_apps.common.models import SourceType
from tradepilot_apps.dictionary.models import FieldDefinition, OwnerType
from tradepilot_apps.evidence.dataclasses.request.create.claim import CreateClaim
from tradepilot_apps.evidence.dataclasses.request.get.claim import GetAllClaims, GetClaim
from tradepilot_apps.evidence.dataclasses.request.update.claim_verify import VerifyClaim
from tradepilot_apps.evidence.models import ErasedPerson, EvidenceClaim
from tradepilot_apps.evidence.serializers.response.get.claim import ClaimResponseSerializer
from tradepilot_apps.evidence.serializers.response.get_all.claim import ClaimListResponseSerializer
from tradepilot_apps.evidence.services.claim_verification import ClaimVerification
from tradepilot_apps.evidence.services.evidence_intake import EvidenceIntake
from tradepilot_apps.evidence.services.guards import COLUMN_BACKED_KEYS
from tradepilot_apps.evidence.utils import ClaimUtils

logger = logging.getLogger(__name__)


class ClaimView:
    """Claims enter through EvidenceIntake and are never edited or deleted; a person can add one, which is how a
    value is corrected. Claims from a RESTRICTED source are hidden unless a MANAGER or ADMIN asks for them.
    The value and note are never logged."""

    def __init__(self) -> None:
        self.data_create = "Evidence added"
        self.data_verify = "Claim confirmed"
        self.data_get = "Claim fetched"
        self.data_get_all = "Claims fetched"
        self.data_no_match = "Claim not found"

    @Common(response_handler=ClaimResponseSerializer).exception_handler
    def create_extract(self, params: CreateClaim) -> Response:
        company = Company.get_active(params.company_id)
        assert_can_edit(params.user_id, company.created_by_id, company.owner_id)
        definition = FieldDefinition.get_live(params.field_key.strip())
        if definition is None:
            raise NotFoundError("Field not found")
        if definition.field_key in COLUMN_BACKED_KEYS:
            raise BusinessRuleError(Constants.sales_owner_is_company_owner)
        if definition.owner_type == OwnerType.SALES:
            raise BusinessRuleError(Constants.sales_field_use_profile)
        if ErasedPerson.blocks_value(params.value) or ErasedPerson.blocks_value(params.note.split()):
            raise BusinessRuleError(Constants.import_value_erased)
        claim = EvidenceIntake.add_claim(
            company=company, definition=definition, value=params.value, source_type=SourceType.USER_ENTRY,
            supporting_evidence=params.note.strip(), entered_by=User.get_active(params.user_id),
        )
        logger.info("Evidence added: claim_id=%s company_id=%s field=%s by user_id=%s",
                    claim.claim_id, company.company_id, definition.field_key, params.user_id)
        mapper = ClaimUtils()
        row = EvidenceClaim.get(claim.claim_id, mapper.db_columns)
        return Response(
            status=status.HTTP_201_CREATED, data=Utils.success_response_data(message=self.data_create, data=mapper.mapper([row])[0])
        )

    @Common(response_handler=ClaimResponseSerializer).exception_handler
    def verify_extract(self, params: VerifyClaim) -> Response:
        claim = ClaimVerification.verify(params.claim_id, User.get_active(params.user_id), params.note)
        logger.info("Claim confirmed: claim_id=%s replaces claim_id=%s by user_id=%s", claim.claim_id, params.claim_id, params.user_id)
        mapper = ClaimUtils()
        row = EvidenceClaim.get(claim.claim_id, mapper.db_columns)
        return Response(
            status=status.HTTP_201_CREATED, data=Utils.success_response_data(message=self.data_verify, data=mapper.mapper([row])[0])
        )

    @Common(response_handler=ClaimResponseSerializer).exception_handler
    def get_extract(self, params: GetClaim) -> Response:
        self._check_restricted_access(params.include_restricted, params.user_id)
        mapper = ClaimUtils(columns_required=params.values_list)
        row = EvidenceClaim.get(params.claim_id, mapper.db_columns, include_restricted=params.include_restricted)
        if row is None:
            raise NotFoundError(self.data_no_match)
        return Response(
            status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_get, data=mapper.mapper([row])[0])
        )

    @Common(response_handler=ClaimListResponseSerializer).exception_handler
    def get_all_extract(self, params: GetAllClaims) -> Response:
        self._check_restricted_access(params.include_restricted, params.user_id)
        if params.company_id is not None and Company.get(params.company_id, ["company_id"]) is None:
            raise NotFoundError("Company not found")
        mapper = ClaimUtils(columns_required=params.values_list)
        rows = EvidenceClaim.get_all(
            values=mapper.db_columns,
            ordering=mapper.ordering_for(params.sort_by, params.is_descending),
            filter_key=mapper.filter_column_for(params.filter_key),
            filter_value=params.filter_value,
            search_key=params.search_key,
            from_date=params.from_date,
            to_date=params.to_date,
            named_filters=params.named_filters,
            current_only=params.current_only,
            include_restricted=params.include_restricted,
        )
        return Response(
            status=status.HTTP_200_OK,
            data=Utils.success_response_data(message=self.data_get_all, data=page_of(rows, mapper, params)),
        )

    @staticmethod
    def _check_restricted_access(include_restricted: bool, user_id: int | None) -> None:
        if not include_restricted:
            return
        user = User.get_active(user_id) if user_id is not None else None
        if user is None or user.role not in MANAGER_ROLES:
            raise ForbiddenError(Constants.restricted_evidence_forbidden)
