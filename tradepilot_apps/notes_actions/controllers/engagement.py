from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from tradepilot_apps.common.serializer_validations import SerializerValidations
from tradepilot_apps.common.swagger import SwaggerPage
from tradepilot_apps.notes_actions.serializers.request.get.engagement import GetEngagementSerializer
from tradepilot_apps.notes_actions.serializers.response.get.engagement import EngagementResponseSerializer
from tradepilot_apps.notes_actions.views.engagement import EngagementView


class EngagementViewController:
    @staticmethod
    @extend_schema(
        summary="Get the derived engagement summary",
        description="The company's engagement summary: first and last contact, outreach attempts, the latest response and "
        "sentiment, the status per channel, meetings, the requirement, objection and sample feedback from notes, samples "
        "and quotations sent, and the next follow-up. **Computed on every read from the company's actions and notes, "
        "never stored, and cannot be written** (these dictionary fields are DERIVED). Each value lists the ids of the "
        "actions (`sourceActionIds`) and notes (`sourceNoteIds`) it was worked out from. `fieldKey` is the dictionary "
        "key, shown once that dictionary row is APPROVED (null before). Outreach is a DONE action with a channel; an "
        "outcome of NOT_APPLICABLE counts as no response information. Deleted actions and notes, and those of a "
        "deactivated company, do not count.",
        parameters=[OpenApiParameter(name="company_id", description="Company id", required=True, type=OpenApiTypes.INT,
                                     location=OpenApiParameter.QUERY)],
        responses=SwaggerPage.response(description="The engagement summary", response=EngagementResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetEngagementSerializer).validate
    def get(request: Request) -> Response:
        return EngagementView().get_extract(params=request.params)
