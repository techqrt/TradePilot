import logging

from django.db import transaction
from rest_framework import status
from rest_framework.response import Response

from tradepilot_apps.accounts.models import User
from tradepilot_apps.common.common import Common
from tradepilot_apps.common.exceptions import NotFoundError
from tradepilot_apps.common.pagination import page_of
from tradepilot_apps.common.utils import Utils
from tradepilot_apps.companies.models import Company
from tradepilot_apps.evidence.dataclasses.request.get.conflict import GetAllConflicts
from tradepilot_apps.evidence.dataclasses.request.update.conflict import ResolveConflict
from tradepilot_apps.evidence.models import ConflictSet
from tradepilot_apps.evidence.serializers.response.get.conflict import ConflictResponseSerializer
from tradepilot_apps.evidence.serializers.response.get_all.conflict import ConflictListResponseSerializer
from tradepilot_apps.evidence.utils import ConflictUtils

logger = logging.getLogger(__name__)


class ConflictView:
    """Nothing is chosen silently: a conflict is decided by a MANAGER or ADMIN, with a note. The note is not logged."""

    def __init__(self) -> None:
        self.data_resolve = "Conflict decided"
        self.data_get_all = "Conflicts fetched"
        self.data_no_match = "Conflict not found"

    @Common(response_handler=ConflictListResponseSerializer).exception_handler
    def get_all_extract(self, params: GetAllConflicts) -> Response:
        if params.company_id is not None and Company.get(params.company_id, ["company_id"]) is None:
            raise NotFoundError("Company not found")
        mapper = ConflictUtils(columns_required=params.values_list)
        rows = ConflictSet.get_all(
            values=mapper.db_columns,
            ordering=mapper.ordering_for(params.sort_by, params.is_descending),
            filter_key=mapper.filter_column_for(params.filter_key),
            filter_value=params.filter_value,
            named_filters=params.named_filters,
        )
        return Response(
            status=status.HTTP_200_OK,
            data=Utils.success_response_data(message=self.data_get_all, data=page_of(rows, mapper, params)),
        )

    @Common(response_handler=ConflictResponseSerializer).exception_handler
    def resolve_extract(self, params: ResolveConflict) -> Response:
        if ConflictSet.get(params.conflict_id, ["conflict_id"]) is None:  # also hides conflicts of inactive companies
            raise NotFoundError(self.data_no_match)
        person = User.get_active(params.user_id)
        with transaction.atomic():
            if params.claim_id is not None:
                ConflictSet.resolve(params.conflict_id, params.claim_id, person, params.note)
            else:
                ConflictSet.accept_as_unresolved(params.conflict_id, person, params.note)
        logger.info("Conflict decided: conflict_id=%s claim_id=%s by user_id=%s", params.conflict_id, params.claim_id, params.user_id)
        mapper = ConflictUtils()
        row = ConflictSet.get(params.conflict_id, mapper.db_columns)
        return Response(
            status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_resolve, data=mapper.mapper([row])[0])
        )
