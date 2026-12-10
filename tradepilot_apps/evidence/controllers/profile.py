from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from tradepilot_apps.common.serializer_validations import SerializerValidations
from tradepilot_apps.common.swagger import SwaggerPage
from tradepilot_apps.evidence.serializers.request.get.profile import GetProfileSerializer
from tradepilot_apps.evidence.serializers.response.get.profile import ProfileResponseSerializer
from tradepilot_apps.evidence.views.profile import ProfileView


class ProfileViewController:
    @staticmethod
    @extend_schema(
        summary="Get a company profile",
        description="The company profile: every live dictionary field, grouped by module, with its current value, "
        "verification status (VERIFIED, USER_PROVIDED, INFERRED, UNVERIFIED or CONFLICTING), confidence, last verified "
        "date, conflict flag, the number of claims behind the value and the open research gaps. A field nobody has "
        "researched has `verificationStatus: null` (unknown). Sales Owner is served from the company's owner. The score fields "
        "(opportunity score, sales priority, account/product fit, buying signal, decision-maker access, research confidence) come "
        "from the current score and its dimensions, and last researched date and research status from the latest run that was "
        "not cancelled, all as INFERRED (null when unknown). A value "
        "that rests only on claims from RESTRICTED sources is withheld (`hasRestrictedEvidence: true`, value null). "
        "The 20 engagement facts (first outreach, last contact, response, meeting, sample, quotation...) are worked out from "
        "follow-ups and notes and are not listed here: read them at `notes-actions/engagement/get/`. "
        "Read-only: values change only through evidence intake.",
        parameters=[OpenApiParameter(name="company_id", description="Company id", required=True,
                                     type=OpenApiTypes.INT, location=OpenApiParameter.QUERY)],
        responses=SwaggerPage.response(description="The profile", response=ProfileResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetProfileSerializer).validate
    def get(request: Request) -> Response:
        return ProfileView().get_extract(params=request.params)
