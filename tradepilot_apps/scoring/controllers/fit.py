from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from tradepilot_apps.accounts.permissions import IsAdminRole
from tradepilot_apps.common.serializer_validations import SerializerValidations
from tradepilot_apps.common.swagger import SwaggerPage
from tradepilot_apps.scoring.serializers.request.create.fit_score import CreateFitScoreSerializer
from tradepilot_apps.scoring.serializers.request.get.fit import GetAllFitScoresSerializer, GetFitConfigSerializer
from tradepilot_apps.scoring.serializers.request.update.fit_config import ActivateFitConfigSerializer
from tradepilot_apps.scoring.serializers.response.get.fit import FitConfigResponseSerializer, FitScoreResponseSerializer
from tradepilot_apps.scoring.serializers.response.get_all.fit import FitScoreListResponseSerializer
from tradepilot_apps.scoring.views.fit import FitView

HONEST_LIMIT = (
    "The fit score says how well the company matches what Tanshu wants (country, product category, customer type, employee "
    "band, price position). It is separate from the opportunity score and is never merged into it. A criterion with no data "
    "is not known (null), never zero; the score is null when too few criteria are known."
)


class FitViewController:
    @staticmethod
    @extend_schema(
        summary="Get a fit config",
        description="The rules of the fit score: weights per criterion, wanted employee bands and price positions, minimum known "
        "criteria and who approved it. Without `fit_config_id` the ACTIVE config is returned (404 when none is active). Wanted "
        "countries, categories and customer types come from Tanshu's profile and capabilities, not from here. Any signed-in user.",
        parameters=[OpenApiParameter(name="fit_config_id", required=False, type=OpenApiTypes.INT, location=OpenApiParameter.QUERY)],
        responses=SwaggerPage.response(description="The config", response=FitConfigResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetFitConfigSerializer).validate
    def config_get(request: Request) -> Response:
        return FitView().config_get_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Activate a fit config",
        description="ADMIN only (403 otherwise). Makes a DRAFT fit config ACTIVE and retires the one that was active; the approver "
        "and time are the signed-in ADMIN and now. 404 when the config does not exist; 409 when it is not a DRAFT, its weights do "
        "not add up to 100 or it has no description. Configs are made as DRAFT in the admin site; an activated config is never edited.",
        request=ActivateFitConfigSerializer,
        responses=SwaggerPage.response(description="The config after activation", response=FitConfigResponseSerializer),
    )
    @api_view(["PUT"])
    @permission_classes([IsAdminRole])
    @SerializerValidations(serializer=ActivateFitConfigSerializer).validate
    def config_activate(request: Request) -> Response:
        return FitView().config_activate_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Fit-score a company",
        description=f"Computes the five fit criteria and the fit score for one company from its current profile, under the ACTIVE fit "
        f"config, and stores the result as a new fit score (earlier ones stay). Only the company's creator, its sales owner, a MANAGER "
        f"or an ADMIN (403 otherwise). 404 when the company does not exist; 409 when no fit config is ACTIVE. No model or network call "
        f"is made. {HONEST_LIMIT}",
        request=CreateFitScoreSerializer,
        responses=SwaggerPage.response(description="The new fit score with its criteria", response=FitScoreResponseSerializer, success=201),
    )
    @api_view(["POST"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=CreateFitScoreSerializer).validate
    def score_create(request: Request) -> Response:
        return FitView().score_create_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="List fit scores",
        description=f"The fit history, newest first. The latest score of one company is `company_id` with `limit=1`. Scores of "
        f"deactivated companies are hidden. Each row carries the criteria only on a single create; list rows are summaries. "
        f"Sort with response field names (fitScoreId, overallScore, computedAt, companyName). {HONEST_LIMIT}",
        parameters=[
            *SwaggerPage.get_all_parameters(filter_keys=["company_id", "fit_config_id"]),
            OpenApiParameter(name="company_id", required=False, type=OpenApiTypes.INT, location=OpenApiParameter.QUERY),
            OpenApiParameter(name="fit_config_id", required=False, type=OpenApiTypes.INT, location=OpenApiParameter.QUERY),
        ],
        responses=SwaggerPage.response(description="A page of fit scores", response=FitScoreListResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetAllFitScoresSerializer).validate
    def score_get_all(request: Request) -> Response:
        return FitView().score_get_all_extract(params=request.params)
