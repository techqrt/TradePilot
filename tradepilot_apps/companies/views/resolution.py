import logging

from rest_framework import status
from rest_framework.response import Response

from tradepilot.constants import Constants
from tradepilot_apps.common.common import Common
from tradepilot_apps.common.exceptions import ValidationErrors
from tradepilot_apps.common.pagination import page_of
from tradepilot_apps.common.utils import Utils
from tradepilot_apps.companies.dataclasses.request.get.resolution import GetAllCompanyLinks, GetAllResolution
from tradepilot_apps.companies.dataclasses.request.update.legal_entity import DecideLegalEntity, LookupLegalEntity
from tradepilot_apps.companies.serializers.response.get.legal_entity import LegalEntitiesResponseSerializer
from tradepilot_apps.companies.serializers.response.get_all.resolution import (
    AliasListResponseSerializer, RelationshipListResponseSerializer, ResolutionListResponseSerializer,
)
from tradepilot_apps.companies.services import company_links
from tradepilot_apps.companies.services.legal_entities import LegalEntityRead
from tradepilot_apps.companies.services.resolution import SORTABLE, EntityDecisions, ResolutionQueue
from tradepilot_apps.companies.utils import AliasUtils, RelationshipUtils, ResolutionUtils

logger = logging.getLogger(__name__)


class ResolutionView:
    """Logs ids only: names and a person's note are never logged."""

    def __init__(self) -> None:
        self.data_queue = "Resolution list fetched"
        self.data_confirm = "Legal entity confirmed"
        self.data_reject = "Legal entity rejected"
        self.data_lookup = "GLEIF asked"
        self.data_aliases = "Aliases fetched"
        self.data_relationships = "Relationships fetched"

    @Common(response_handler=ResolutionListResponseSerializer).exception_handler
    def get_all_extract(self, params: GetAllResolution) -> Response:
        mapper = ResolutionUtils(columns_required=params.values_list)
        if params.filter_key:
            mapper.db_column_for(params.filter_key)  # an unknown name is refused as on every list
            raise ValidationErrors([{"filter_key": [Constants.resolution_filter_not_supported]}])
        column = mapper.db_column_for(params.sort_by) if params.sort_by else "display_name"
        if column not in SORTABLE:
            raise ValidationErrors([{"sort_by": [f"{Constants.sort_not_supported} {params.sort_by}"]}])
        rows = ResolutionQueue.rows(
            user_id=params.user_id, search_key=params.search_key, from_date=params.from_date, to_date=params.to_date,
            named_filters=params.named_filters, state=params.state, sort_column=column, descending=params.is_descending,
        )
        return self._answer(self.data_queue, page_of(rows, mapper, params))

    @Common(response_handler=LegalEntitiesResponseSerializer).exception_handler
    def confirm_extract(self, params: DecideLegalEntity) -> Response:
        EntityDecisions.confirm(params.company_id, params.legal_entity_id, params.user_id, params.note)
        logger.info("Legal entity confirmed: company_id=%s legal_entity_id=%s by user_id=%s",
                    params.company_id, params.legal_entity_id, params.user_id)
        return self._answer(self.data_confirm, LegalEntityRead.for_company(params.company_id))

    @Common(response_handler=LegalEntitiesResponseSerializer).exception_handler
    def reject_extract(self, params: DecideLegalEntity) -> Response:
        EntityDecisions.reject(params.company_id, params.legal_entity_id, params.user_id, params.note)
        logger.info("Legal entity rejected: company_id=%s legal_entity_id=%s by user_id=%s",
                    params.company_id, params.legal_entity_id, params.user_id)
        return self._answer(self.data_reject, LegalEntityRead.for_company(params.company_id))

    @Common(response_handler=LegalEntitiesResponseSerializer).exception_handler
    def lookup_extract(self, params: LookupLegalEntity) -> Response:
        outcome = EntityDecisions.lookup(params.company_id, params.user_id)
        logger.info("GLEIF lookup asked: company_id=%s outcome=%s by user_id=%s", params.company_id, outcome, params.user_id)
        return self._answer(self.data_lookup, LegalEntityRead.for_company(params.company_id))

    @Common(response_handler=AliasListResponseSerializer).exception_handler
    def aliases_extract(self, params: GetAllCompanyLinks) -> Response:
        return self._answer(self.data_aliases, self._linked(company_links.aliases, AliasUtils, params))

    @Common(response_handler=RelationshipListResponseSerializer).exception_handler
    def relationships_extract(self, params: GetAllCompanyLinks) -> Response:
        return self._answer(self.data_relationships, self._linked(company_links.relationships, RelationshipUtils, params))

    @staticmethod
    def _linked(read, utils, params: GetAllCompanyLinks) -> dict:
        mapper = utils(columns_required=params.values_list)
        for name, given in (("sort_by", params.sort_by), ("filter_key", params.filter_key)):
            if given and mapper.db_column_for(given) in ("direction", "evidence_claim_count"):
                raise ValidationErrors([{name: [f"{Constants.invalid_column}: {given}"]}])
        columns = [column for column in mapper.db_columns if column != "direction"]
        rows = read(
            params.company_id, columns, ordering=mapper.ordering_for(params.sort_by, params.is_descending),
            filter_key=mapper.filter_column_for(params.filter_key), filter_value=params.filter_value,
            search_key=params.search_key, from_date=params.from_date, to_date=params.to_date,
        )
        return page_of(rows, mapper, params)

    @staticmethod
    def _answer(message: str, data: dict) -> Response:
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=message, data=data))
