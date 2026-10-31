import logging

from rest_framework import status
from rest_framework.response import Response

from tradepilot_apps.accounts.models import User
from tradepilot_apps.common.common import Common
from tradepilot_apps.common.exceptions import NotFoundError
from tradepilot_apps.common.pagination import page_of
from tradepilot_apps.common.utils import Utils
from tradepilot_apps.companies.models import Company
from tradepilot_apps.notes_actions.dataclasses.request.get.suggestion import GetAllSuggestions, GetSuggestion
from tradepilot_apps.notes_actions.dataclasses.request.update.suggestion import AcceptSuggestion, DismissSuggestion
from tradepilot_apps.notes_actions.models import Action, ActionSuggestion
from tradepilot_apps.notes_actions.serializers.response.get.suggestion import (
    AcceptSuggestionResponseSerializer,
    SuggestionResponseSerializer,
)
from tradepilot_apps.notes_actions.serializers.response.get_all.suggestion import SuggestionListResponseSerializer
from tradepilot_apps.notes_actions.utils import ActionUtils, SuggestionUtils

logger = logging.getLogger(__name__)

LABEL = "Recommendation"  # a suggestion is never shown as confirmed buyer intent
EXTRA_NAMES = ("label", "evidenceClaimIds")  # in `values`, but not database columns


class SuggestionView:
    """Suggestions are read-only over HTTP: they are created only by the suggestion intake service. A person can accept
    or dismiss one. This class logs ids only (a suggestion's text can quote a contact)."""

    def __init__(self) -> None:
        self.data_get = "Suggestion fetched"
        self.data_get_all = "Suggestions fetched"
        self.data_accept = "Suggestion accepted"
        self.data_dismiss = "Suggestion dismissed"
        self.data_no_match = "Suggestion not found"

    @Common(response_handler=SuggestionResponseSerializer).exception_handler
    def get_extract(self, params: GetSuggestion) -> Response:
        wanted = params.values_list
        columns = [name for name in wanted if name not in EXTRA_NAMES]
        mapper = SuggestionUtils(columns_required=columns)
        only_extras = bool(wanted) and not columns
        row = ActionSuggestion.get(params.suggestion_id, ["suggestion_id"] if only_extras else mapper.db_columns)
        if row is None:
            raise NotFoundError(self.data_no_match)
        data = {} if only_extras else mapper.mapper([row])[0]
        self._add_extras(data, params.suggestion_id, wanted)
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_get, data=data))

    @Common(response_handler=SuggestionListResponseSerializer).exception_handler
    def get_all_extract(self, params: GetAllSuggestions) -> Response:
        if params.company_id is not None and Company.get(params.company_id, ["company_id"]) is None:
            raise NotFoundError("Company not found")
        wanted = params.values_list
        mapper = SuggestionUtils(columns_required=[name for name in wanted if name not in EXTRA_NAMES])
        rows = ActionSuggestion.get_all(
            values=mapper.db_columns,
            ordering=mapper.ordering_for(params.sort_by, params.is_descending),
            filter_key=mapper.filter_column_for(params.filter_key),
            filter_value=params.filter_value,
            search_key=params.search_key,
            from_date=params.from_date,
            to_date=params.to_date,
            named_filters=params.named_filters,
            min_confidence=params.min_confidence,
        )
        page = page_of(rows, mapper, params)
        if not wanted or "label" in wanted:
            for item in page["data"]:
                item["label"] = LABEL
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_get_all, data=page))

    @Common(response_handler=AcceptSuggestionResponseSerializer).exception_handler
    def accept_extract(self, params: AcceptSuggestion) -> Response:
        suggestion, action = ActionSuggestion.accept(params.suggestion_id, User.get_active(params.user_id), params.overrides)
        logger.info(
            "Suggestion accepted: suggestion_id=%s action_id=%s action_status=%s overrides=%s by user_id=%s",
            suggestion.suggestion_id, action.action_id, action.status, sorted(params.overrides), params.user_id,
        )
        action_mapper = ActionUtils()
        data = {
            "suggestion": self._row(suggestion.suggestion_id),
            "action": action_mapper.mapper([Action.get(action.action_id, action_mapper.db_columns)])[0],
        }
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_accept, data=data))

    @Common(response_handler=SuggestionResponseSerializer).exception_handler
    def dismiss_extract(self, params: DismissSuggestion) -> Response:
        suggestion = ActionSuggestion.dismiss(params.suggestion_id, User.get_active(params.user_id), params.decision_reason)
        logger.info("Suggestion dismissed: suggestion_id=%s by user_id=%s", suggestion.suggestion_id, params.user_id)
        return Response(
            status=status.HTTP_200_OK,
            data=Utils.success_response_data(message=self.data_dismiss, data=self._row(suggestion.suggestion_id)),
        )

    @staticmethod
    def _add_extras(data: dict, suggestion_id: int, wanted: list[str]) -> None:
        if not wanted or "label" in wanted:
            data["label"] = LABEL
        if not wanted or "evidenceClaimIds" in wanted:
            data["evidenceClaimIds"] = ActionSuggestion.claim_ids(suggestion_id)

    @staticmethod
    def _row(suggestion_id: int) -> dict:
        mapper = SuggestionUtils()
        data = mapper.mapper([ActionSuggestion.get(suggestion_id, mapper.db_columns)])[0]
        SuggestionView._add_extras(data, suggestion_id, [])
        return data
