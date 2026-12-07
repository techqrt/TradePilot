from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from tradepilot_apps.common.serializer_validations import SerializerValidations
from tradepilot_apps.common.swagger import SwaggerPage
from tradepilot_apps.companies.serializers.request.get.search import GetSearchSerializer
from tradepilot_apps.companies.serializers.response.get.search import SearchResponseSerializer
from tradepilot_apps.companies.views.search import SearchView


class SearchViewController:
    @staticmethod
    @extend_schema(
        summary="Search companies and contacts",
        description="The header search box. Any signed-in user. Companies match on name, domain and aliases; contacts on name, "
        "email and job title (any letter case). Each group returns up to `limit` rows in alphabetical order and `totalCount` for "
        "all matches, so the screen can offer 'see all' on the company or contact list with the same `search_key`. Deactivated "
        "companies and their contacts are not found. HS codes, phone numbers, notes and follow-ups are not searched. The term "
        "is not logged.",
        parameters=[
            OpenApiParameter(name="search_key", description="What to look for, at least 2 characters", required=True, type=str,
                             location=OpenApiParameter.QUERY),
            OpenApiParameter(name="limit", description="Rows per group (1 to 10, default 5)", required=False, type=int,
                             location=OpenApiParameter.QUERY),
        ],
        responses=SwaggerPage.response(description="Matching companies and contacts", response=SearchResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetSearchSerializer).validate
    def get(request: Request) -> Response:
        return SearchView().get_extract(params=request.params)
