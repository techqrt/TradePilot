from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from tradepilot_apps.common.serializer_validations import SerializerValidations
from tradepilot_apps.common.swagger import SwaggerPage
from tradepilot_apps.scoring.models import PriorityTier, ScoredByType
from tradepilot_apps.scoring.serializers.request.create.manual_score import CreateManualScoreSerializer
from tradepilot_apps.scoring.serializers.request.create.score import CreateScoreSerializer
from tradepilot_apps.scoring.serializers.request.get.scoring import GetAllScoresSerializer, GetScoreSerializer
from tradepilot_apps.scoring.serializers.response.get.score import ScoreResponseSerializer
from tradepilot_apps.scoring.serializers.response.get_all.score import ScoreListResponseSerializer
from tradepilot_apps.scoring.views.score import ScoreView

HONEST_LIMIT = (
    "The values measure how completely and reliably the company's profile is known (evidence-weighted coverage of the "
    "fields behind each dimension), not commercial fit. A dimension with no data has a null value, never zero; the overall "
    "score is null when too few dimensions have data."
)


class ScoreViewController:
    @staticmethod
    @extend_schema(
        summary="Score a company",
        description=f"Computes the eleven dimensions and the overall score for one company from its current profile, under "
        f"the ACTIVE scoring config, and stores the result as a new score (earlier scores stay). Only the company's creator, "
        f"its sales owner, a MANAGER or an ADMIN (403 otherwise). 404 when the company does not exist; 409 when no scoring "
        f"config is ACTIVE. No model or network call is made. {HONEST_LIMIT}",
        request=CreateScoreSerializer,
        responses=SwaggerPage.response(description="The new score with its components", response=ScoreResponseSerializer, success=201),
    )
    @api_view(["POST"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=CreateScoreSerializer).validate
    def create(request: Request) -> Response:
        return ScoreView().create_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Save a manual score",
        description="A person's own score for a company: each entry of `components` is a dimension with a value (0 to 100) and a "
        "rationale; each dimension at most once. The overall score and tier are calculated with the ACTIVE scoring config; a "
        "dimension left out has no value. Fewer dimensions than the config needs for an overall score is a 400. It becomes the "
        "company's current score until a newer manual score replaces it; later system scores do not. `recommended_next_action` "
        "is only recorded: no follow-up is created. Only the company's creator, its sales owner, a MANAGER or an ADMIN (403 "
        "otherwise). 404 when the company does not exist; 409 when no scoring config is ACTIVE.",
        request=CreateManualScoreSerializer,
        responses=SwaggerPage.response(description="The new score with its components", response=ScoreResponseSerializer, success=201),
    )
    @api_view(["POST"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=CreateManualScoreSerializer).validate
    def create_manual(request: Request) -> Response:
        return ScoreView().create_manual_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Get one opportunity score",
        description=f"One score with every dimension: value, why there is no value, rationale, the weight it carried and the "
        f"evidence claims behind it (claims from RESTRICTED sources are not listed). Any signed-in user. {HONEST_LIMIT}",
        parameters=[OpenApiParameter(name="score_id", required=True, type=OpenApiTypes.INT, location=OpenApiParameter.QUERY)],
        responses=SwaggerPage.response(description="The score", response=ScoreResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetScoreSerializer).validate
    def get(request: Request) -> Response:
        return ScoreView().get_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="List opportunity scores",
        description="The score history, newest first (no components; use `score/get` for those). For the latest score of a "
        "company send company_id with limit=1. Scores of a deactivated company are never returned (404 when company_id points "
        "at one). Sort with response field names (scoreId, computedAt, overallScore, companyId); filter_key: companyId, "
        "configId, priorityTier, scoredByType.",
        parameters=[
            *SwaggerPage.get_all_parameters(filter_keys=["companyId", "configId", "priorityTier", "scoredByType"]),
            OpenApiParameter(name="company_id", required=False, type=OpenApiTypes.INT, location=OpenApiParameter.QUERY),
            OpenApiParameter(name="config_id", required=False, type=OpenApiTypes.INT, location=OpenApiParameter.QUERY),
            OpenApiParameter(name="priority_tier", required=False, type=OpenApiTypes.STR, location=OpenApiParameter.QUERY,
                             enum=[value.value for value in PriorityTier]),
            OpenApiParameter(name="scored_by_type", required=False, type=OpenApiTypes.STR, location=OpenApiParameter.QUERY,
                             enum=[value.value for value in ScoredByType]),
        ],
        responses=SwaggerPage.response(description="A page of scores", response=ScoreListResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetAllScoresSerializer).validate
    def get_all(request: Request) -> Response:
        return ScoreView().get_all_extract(params=request.params)
