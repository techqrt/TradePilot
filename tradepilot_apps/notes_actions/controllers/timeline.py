from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from tradepilot_apps.common.serializer_validations import SerializerValidations
from tradepilot_apps.common.swagger import SwaggerPage
from tradepilot_apps.notes_actions.serializers.request.get.timeline import GetTimelineSerializer
from tradepilot_apps.notes_actions.serializers.response.get_all.timeline import TimelineListResponseSerializer
from tradepilot_apps.notes_actions.services.timeline import KINDS
from tradepilot_apps.notes_actions.views.timeline import TimelineView


def _int(name: str, description: str) -> OpenApiParameter:
    return OpenApiParameter(name=name, description=description, required=False, type=OpenApiTypes.INT, location=OpenApiParameter.QUERY)


class TimelineViewController:
    @staticmethod
    @extend_schema(
        summary="List a company's or contact's history",
        description="The history of one company or one contact (send `company_id`, `contact_id` or both): its notes, its "
        "actions and the decisions taken on suggestions, merged and in time order, newest first unless `sort_order=asc`. A "
        "note happens when it was written, an action when it was finished (DONE) or otherwise created, a suggestion "
        "decision when it was made; suggestions nobody has decided are not history. Each item has a `kind` (NOTE, "
        "ACTION, SUGGESTION_DECISION) and the fields of the other kinds are null. `kind` narrows the list. `from_date` / "
        "`to_date` (DD-MM-YY, both days included) bound when things happened. A page past the last is a 400; a missing or "
        "deactivated company or contact is a 404. Read-only.",
        parameters=[
            _int("company_id", "Company id"), _int("contact_id", "Contact id"),
            OpenApiParameter(name="kind", required=False, type=OpenApiTypes.STR, location=OpenApiParameter.QUERY, enum=list(KINDS)),
            OpenApiParameter(name="sort_order", required=False, type=OpenApiTypes.STR, location=OpenApiParameter.QUERY, enum=["asc", "desc"], default="desc"),
            OpenApiParameter(name="from_date", description="On or after this day (DD-MM-YY)", required=False, type=OpenApiTypes.STR, location=OpenApiParameter.QUERY),
            OpenApiParameter(name="to_date", description="On or before this day (DD-MM-YY)", required=False, type=OpenApiTypes.STR, location=OpenApiParameter.QUERY),
            OpenApiParameter(name="page_num", required=False, type=OpenApiTypes.INT, location=OpenApiParameter.QUERY, default=1),
            OpenApiParameter(name="limit", required=False, type=OpenApiTypes.INT, location=OpenApiParameter.QUERY),
        ],
        responses=SwaggerPage.response(description="A page of the history", response=TimelineListResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetTimelineSerializer).validate
    def get_all(request: Request) -> Response:
        return TimelineView().get_all_extract(params=request.params)
