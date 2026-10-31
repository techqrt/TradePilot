from rest_framework import status
from rest_framework.response import Response

from tradepilot.constants import Constants
from tradepilot_apps.accounts.models import User
from tradepilot_apps.accounts.permissions import MANAGER_ROLES
from tradepilot_apps.common.common import Common
from tradepilot_apps.common.exceptions import ForbiddenError, NotFoundError
from tradepilot_apps.common.pagination import page_of
from tradepilot_apps.common.utils import Utils
from tradepilot_apps.companies.models import Company
from tradepilot_apps.evidence.dataclasses.request.get.claim import GetAllClaims, GetClaim
from tradepilot_apps.evidence.models import EvidenceClaim
from tradepilot_apps.evidence.serializers.response.get.claim import ClaimResponseSerializer
from tradepilot_apps.evidence.serializers.response.get_all.claim import ClaimListResponseSerializer
from tradepilot_apps.evidence.utils import ClaimUtils


class ClaimView:
    """Claims are read-only over HTTP: they enter through EvidenceIntake and are never edited or deleted.
    Claims from a RESTRICTED source are hidden unless a MANAGER or ADMIN asks for them."""

    def __init__(self) -> None:
        self.data_get = "Claim fetched"
        self.data_get_all = "Claims fetched"
        self.data_no_match = "Claim not found"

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
