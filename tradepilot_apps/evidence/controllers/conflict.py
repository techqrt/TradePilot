from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from tradepilot_apps.accounts.permissions import IsManagerOrAdminRole
from tradepilot_apps.common.serializer_validations import SerializerValidations
from tradepilot_apps.common.swagger import SwaggerPage
from tradepilot_apps.evidence.models import ConflictStatus
from tradepilot_apps.evidence.serializers.request.get.conflict import GetAllConflictsSerializer
from tradepilot_apps.evidence.serializers.request.update.conflict import ResolveConflictSerializer
from tradepilot_apps.evidence.serializers.request.update.conflict_reopen import ReopenConflictSerializer
from tradepilot_apps.evidence.serializers.response.get.conflict import ConflictResponseSerializer
from tradepilot_apps.evidence.serializers.response.get_all.conflict import ConflictListResponseSerializer
from tradepilot_apps.evidence.views.conflict import ConflictView


class ConflictViewController:
    @staticmethod
    @extend_schema(
        summary="List evidence conflicts",
        description="List conflicts: competing claims about one field of a company, newest first. Every competing "
        "claim stays visible (`evidence/claim/get_all/?conflict_set_id=`). Sort with response field names (conflictId, "
        "createdAt, status, resolvedAt); filter_key: status, companyId, fieldKey.",
        parameters=[
            *SwaggerPage.get_all_parameters(filter_keys=["status", "companyId"]),
            OpenApiParameter(name="company_id", required=False, type=OpenApiTypes.INT, location=OpenApiParameter.QUERY),
            OpenApiParameter(name="status", required=False, type=OpenApiTypes.STR, location=OpenApiParameter.QUERY,
                             enum=[status.value for status in ConflictStatus]),
            OpenApiParameter(name="field_key", required=False, type=OpenApiTypes.STR, location=OpenApiParameter.QUERY),
        ],
        responses=SwaggerPage.response(description="A page of conflicts", response=ConflictListResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetAllConflictsSerializer).validate
    def get_all(request: Request) -> Response:
        return ConflictView().get_all_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Decide an evidence conflict (MANAGER or ADMIN)",
        description="Decide an OPEN conflict. MANAGER or ADMIN only (403 otherwise). Either choose one of the "
        "conflict's own claims (`claim_id`) or accept the disagreement as unresolved (`accept_as_unresolved: true`); "
        "a `note` is always required. The profile field is rebuilt. Every competing claim stays visible. An already "
        "decided conflict is a 409.",
        request=ResolveConflictSerializer,
        responses=SwaggerPage.response(description="The decided conflict", response=ConflictResponseSerializer),
    )
    @api_view(["PUT"])
    @permission_classes([IsManagerOrAdminRole])
    @SerializerValidations(serializer=ResolveConflictSerializer).validate
    def resolve(request: Request) -> Response:
        return ConflictView().resolve_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Reopen a decided conflict (MANAGER or ADMIN)",
        description="Open a RESOLVED or ACCEPTED_AS_UNRESOLVED conflict again, with a required `note`. MANAGER or ADMIN "
        "only. The decision it had stays in `earlierDecisions`; the profile field shows CONFLICTING until it is decided "
        "again. 409 when it is still open, when a newer conflict exists for the field, or when the current evidence no "
        "longer disagrees.",
        request=ReopenConflictSerializer,
        responses=SwaggerPage.response(description="The reopened conflict", response=ConflictResponseSerializer),
    )
    @api_view(["PUT"])
    @permission_classes([IsManagerOrAdminRole])
    @SerializerValidations(serializer=ReopenConflictSerializer).validate
    def reopen(request: Request) -> Response:
        return ConflictView().reopen_extract(params=request.params)
