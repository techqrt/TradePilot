import logging

from django.contrib.auth import get_user_model
from rest_framework import status
from rest_framework.response import Response

from tradepilot_apps.common.common import Common
from tradepilot_apps.common.exceptions import NotFoundError
from tradepilot_apps.common.pagination import page_of
from tradepilot_apps.common.utils import Utils
from tradepilot_apps.companies.access import assert_can_edit
from tradepilot_apps.companies.models import Company
from tradepilot_apps.evidence.models import EvidenceClaim
from tradepilot_apps.scoring.dataclasses.request.create.manual_score import CreateManualScore
from tradepilot_apps.scoring.dataclasses.request.create.score import CreateScore
from tradepilot_apps.scoring.dataclasses.request.get.scoring import GetAllScores, GetScore
from tradepilot_apps.scoring.models import OpportunityScore, OpportunityScoreComponent
from tradepilot_apps.scoring.serializers.response.get.score import ScoreResponseSerializer
from tradepilot_apps.scoring.serializers.response.get_all.score import ScoreListResponseSerializer
from tradepilot_apps.scoring.services.scoring_engine import ScoringEngine
from tradepilot_apps.scoring.utils import ScoreUtils

logger = logging.getLogger(__name__)

NOT_FOUND = "Opportunity score not found"


class ScoreView:
    """Scoring a company on request and reading the history. A score is never edited or deleted; a new request makes a new
    row. Logs ids only."""

    def __init__(self) -> None:
        self.data_create = "Company scored"
        self.data_get = "Opportunity score fetched"
        self.data_get_all = "Opportunity scores fetched"

    @Common(response_handler=ScoreResponseSerializer).exception_handler
    def create_extract(self, params: CreateScore) -> Response:
        company = Company.get(params.company_id, ["created_by_id", "owner_id"])
        if company is None:
            raise NotFoundError("Company not found")
        assert_can_edit(params.user_id, company["created_by_id"], company["owner_id"])
        score = ScoringEngine.score_company(params.company_id)  # 409 when no config is ACTIVE
        logger.info("Company scored: score_id=%s company_id=%s by user_id=%s", score.pk, params.company_id, params.user_id)
        return Response(status=status.HTTP_201_CREATED, data=Utils.success_response_data(message=self.data_create, data=self._detail(score.pk)))

    @Common(response_handler=ScoreResponseSerializer).exception_handler
    def create_manual_extract(self, params: CreateManualScore) -> Response:
        company = Company.get(params.company_id, ["created_by_id", "owner_id"])
        if company is None:
            raise NotFoundError("Company not found")
        assert_can_edit(params.user_id, company["created_by_id"], company["owner_id"])
        score = ScoringEngine.score_manually(  # 409 when no config is ACTIVE
            params.company_id, get_user_model().objects.get(pk=params.user_id), params.components,
            recommended_product=params.recommended_product, recommended_next_action=params.recommended_next_action,
            pitch_angle=params.pitch_angle,
        )
        logger.info("Company scored by hand: score_id=%s company_id=%s by user_id=%s", score.pk, params.company_id, params.user_id)
        return Response(status=status.HTTP_201_CREATED, data=Utils.success_response_data(message=self.data_create, data=self._detail(score.pk)))

    @Common(response_handler=ScoreResponseSerializer).exception_handler
    def get_extract(self, params: GetScore) -> Response:
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_get, data=self._detail(params.score_id)))

    @Common(response_handler=ScoreListResponseSerializer).exception_handler
    def get_all_extract(self, params: GetAllScores) -> Response:
        if params.company_id is not None and Company.get(params.company_id, ["company_id"]) is None:
            raise NotFoundError("Company not found")
        mapper = ScoreUtils(columns_required=params.values_list)
        rows = OpportunityScore.get_all(
            values=mapper.db_columns,
            ordering=mapper.ordering_for(params.sort_by, params.is_descending),
            filter_key=mapper.filter_column_for(params.filter_key),
            filter_value=params.filter_value,
            named_filters=params.named_filters,
        )
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_get_all, data=page_of(rows, mapper, params)))

    @staticmethod
    def _detail(score_id: int) -> dict:
        mapper = ScoreUtils(columns_required=[])
        row = OpportunityScore.get(score_id, mapper.db_columns)
        if row is None:
            raise NotFoundError(NOT_FOUND)
        data = mapper.mapper([row])[0]
        components = list(OpportunityScoreComponent.objects.filter(score_id=score_id).order_by("dimension"))
        # A claim whose source was marked RESTRICTED after the score was made is not named, as everywhere else.
        visible: dict[int, list[int]] = {}
        pairs = EvidenceClaim.visible(False).filter(score_components__score_id=score_id).order_by("pk").values_list("score_components", "pk")
        for component_id, claim_id in pairs:
            visible.setdefault(component_id, []).append(claim_id)
        data["components"] = [
            {
                "dimension": component.dimension, "value": component.value,
                "insufficientDataReason": component.insufficient_data_reason, "rationale": component.rationale,
                "weightUsed": float(component.weight_used) if component.weight_used is not None else None,
                "evidenceClaimIds": visible.get(component.pk, []),
            }
            for component in components
        ]
        return data
