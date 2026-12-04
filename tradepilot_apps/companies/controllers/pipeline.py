from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from tradepilot_apps.common.serializer_validations import SerializerValidations
from tradepilot_apps.common.swagger import SwaggerPage
from tradepilot_apps.companies.serializers.request.get.pipeline import GetAllPipelineSerializer, GetPipelineSummarySerializer
from tradepilot_apps.companies.serializers.response.get.pipeline import PipelineSummaryResponseSerializer
from tradepilot_apps.companies.serializers.response.get_all.pipeline import PipelineListResponseSerializer
from tradepilot_apps.companies.services.pipeline import STAGE_FILTERS
from tradepilot_apps.companies.views.pipeline import PipelineView


def query(name: str, description: str, kind=OpenApiTypes.STR, enum=None) -> OpenApiParameter:
    return OpenApiParameter(name=name, description=description, required=False, type=kind, enum=enum, location=OpenApiParameter.QUERY)


FILTERS = [query("country_code", "Only this country (two letters)"), query("owner_id", "Only companies of this sales owner", OpenApiTypes.INT)]


class PipelineViewController:
    @staticmethod
    @extend_schema(
        summary="List companies with their pipeline values",
        description="Every active company with its stage, value, probability, weighted value, dates and statuses, main product "
        "category, business model, contact count and current score (the latest manual one, else the latest system one; `systemScore` "
        "is shown beside it). Any signed-in user. `search_key` looks at the name, domain "
        "and aliases; `stage`, `owner_id` and `country_code` combine (`stage=NONE` has no stage, `UNRECOGNISED` an old value "
        "outside the list). `sort_by`: displayName, opportunityValue, probability, expectedOrderDate or latestScore; unknown "
        "values come last. `filter_key` is not used here. Amounts are in `currency`. Unknown is null, never 0. Stage and values "
        "are changed with `profile/field/update`.",
        parameters=[*SwaggerPage.get_all_parameters(filter_keys=[]), query("stage", "One stage", enum=list(STAGE_FILTERS)), *FILTERS],
        responses=SwaggerPage.response(description="A page of the pipeline", response=PipelineListResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetAllPipelineSerializer).validate
    def get_all(request: Request) -> Response:
        return PipelineView().get_all_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Totals per pipeline stage",
        description="How many companies are in each stage, their total and weighted value, those with no stage or an unrecognised "
        "one, and the number of companies altogether. Any signed-in user. A total is null when nothing there has a usable value; "
        "saved values outside the rules are counted as companies but not added up.",
        parameters=[query("search_key", "Name, domain or alias"), *FILTERS],
        responses=SwaggerPage.response(description="Totals", response=PipelineSummaryResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetPipelineSummarySerializer).validate
    def summary(request: Request) -> Response:
        return PipelineView().summary_extract(params=request.params)
