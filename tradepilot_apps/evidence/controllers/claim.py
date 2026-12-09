from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from tradepilot_apps.accounts.permissions import IsManagerOrAdminRole
from tradepilot_apps.common.models import SourceType, VerificationStatus
from tradepilot_apps.common.serializer_validations import SerializerValidations
from tradepilot_apps.common.swagger import SwaggerPage
from tradepilot_apps.evidence.serializers.request.create.claim import CreateClaimSerializer
from tradepilot_apps.evidence.serializers.request.update.claim_verify import VerifyClaimSerializer
from tradepilot_apps.evidence.serializers.request.get.claim import GetAllClaimsSerializer, GetClaimSerializer
from tradepilot_apps.evidence.serializers.response.get.claim import ClaimResponseSerializer
from tradepilot_apps.evidence.serializers.response.get_all.claim import ClaimListResponseSerializer
from tradepilot_apps.evidence.views.claim import ClaimView

RESTRICTED = OpenApiParameter(
    name="include_restricted", required=False, type=OpenApiTypes.BOOL, location=OpenApiParameter.QUERY, default=False,
    description="Also return claims from RESTRICTED sources. MANAGER or ADMIN only (403 otherwise).",
)


class ClaimViewController:
    @staticmethod
    @extend_schema(
        summary="Add evidence about a company",
        description="A person adds or corrects what is known about a researched field. The claim is USER_PROVIDED under "
        "their name, with an optional note; it never becomes VERIFIED by itself, and no earlier claim is edited. On a "
        "single-value field a value that disagrees with research opens a conflict for a MANAGER or ADMIN to decide; on a "
        "list field the value is added. The person's own earlier entry is superseded. It does not close research gaps. "
        "Company creator, sales owner, MANAGER or ADMIN. Sales fields use `profile/field/update/` (409); a field that "
        "does not accept user entry is a 403; a value naming an erased person is a 409.",
        request=CreateClaimSerializer,
        responses=SwaggerPage.response(description="The new claim", response=ClaimResponseSerializer, success=201),
    )
    @api_view(["POST"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=CreateClaimSerializer).validate
    def create(request: Request) -> Response:
        return ClaimView().create_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Confirm a claim against its source (MANAGER or ADMIN)",
        description="A MANAGER or ADMIN who has checked a researched claim against the source it cites confirms it, with a "
        "required `note`. This adds a new VERIFIED claim with the same value, source category, source and quoted line, "
        "the confirmer and the time, and replaces the old claim (which is kept). The source category does not change, so "
        "a field that needs two categories still needs a second one. 404 for an unknown or restricted claim; 409 when "
        "the claim is not current, is part of a conflict, is already verified, has no source, quote or value, the field "
        "does not take a person's entry, or the value names an erased person.",
        request=VerifyClaimSerializer,
        responses=SwaggerPage.response(description="The new VERIFIED claim", response=ClaimResponseSerializer, success=201),
    )
    @api_view(["POST"])
    @permission_classes([IsManagerOrAdminRole])
    @SerializerValidations(serializer=VerifyClaimSerializer).validate
    def verify(request: Request) -> Response:
        return ClaimView().verify_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Get one evidence claim",
        description="Get one claim: the evidence object (field, value, source, source type, source date, supporting "
        "evidence, confidence, last verified, status, retrieved date). Read-only: claims are never edited or deleted. "
        "A claim from a RESTRICTED source is a 404 unless `include_restricted=true` (MANAGER or ADMIN).",
        parameters=[OpenApiParameter(name="claim_id", required=True, type=OpenApiTypes.INT, location=OpenApiParameter.QUERY),
                    RESTRICTED, *SwaggerPage.get_parameters()],
        responses=SwaggerPage.response(description="The claim", response=ClaimResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetClaimSerializer).validate
    def get(request: Request) -> Response:
        return ClaimView().get_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="List evidence claims",
        description="List claims, a page at a time, oldest first. Superseded claims are included (with "
        "`supersededById`) unless `current_only=true`. Claims from RESTRICTED sources are left out unless "
        "`include_restricted=true` (MANAGER or ADMIN). Claims of a deactivated company are never returned (404 when "
        "company_id points at one). `search_key` looks in the supporting evidence. Sort with response field names "
        "(claimId, createdAt, confidence, lastVerifiedAt, verificationStatus, sourceType); filter_key: "
        "verificationStatus, sourceType, evidenceScope, isAiGenerated, companyId, conflictSetId.",
        parameters=[
            *SwaggerPage.get_all_parameters(filter_keys=["verificationStatus", "sourceType", "evidenceScope", "isAiGenerated", "companyId", "conflictSetId"]),
            OpenApiParameter(name="company_id", required=False, type=OpenApiTypes.INT, location=OpenApiParameter.QUERY),
            OpenApiParameter(name="field_key", required=False, type=OpenApiTypes.STR, location=OpenApiParameter.QUERY),
            OpenApiParameter(name="verification_status", required=False, type=OpenApiTypes.STR, location=OpenApiParameter.QUERY,
                             enum=[status.value for status in VerificationStatus]),
            OpenApiParameter(name="conflict_set_id", required=False, type=OpenApiTypes.INT, location=OpenApiParameter.QUERY),
            OpenApiParameter(name="source_type", required=False, type=OpenApiTypes.STR, location=OpenApiParameter.QUERY,
                             enum=[source.value for source in SourceType]),
            OpenApiParameter(name="current_only", required=False, type=OpenApiTypes.BOOL, location=OpenApiParameter.QUERY, default=False,
                             description="Leave out claims that a later claim superseded"),
            RESTRICTED,
        ],
        responses=SwaggerPage.response(description="A page of claims", response=ClaimListResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetAllClaimsSerializer).validate
    def get_all(request: Request) -> Response:
        return ClaimView().get_all_extract(params=request.params)
