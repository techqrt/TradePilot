from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from tradepilot_apps.common.models import VerificationStatus
from tradepilot_apps.common.serializer_validations import SerializerValidations
from tradepilot_apps.common.swagger import SwaggerPage
from tradepilot_apps.notes_actions.models.action_suggestion import SuggestionState, SuggestionType
from tradepilot_apps.notes_actions.serializers.request.get.suggestion import (
    GetAllSuggestionsSerializer,
    GetSuggestionSerializer,
)
from tradepilot_apps.notes_actions.serializers.request.update.suggestion import (
    AcceptSuggestionSerializer,
    DismissSuggestionSerializer,
)
from tradepilot_apps.notes_actions.serializers.response.get.suggestion import (
    AcceptSuggestionResponseSerializer,
    SuggestionResponseSerializer,
)
from tradepilot_apps.notes_actions.serializers.response.get_all.suggestion import SuggestionListResponseSerializer
from tradepilot_apps.notes_actions.views.suggestion import SuggestionView

NOT_CONFIRMED = (
    "A suggestion is a recommendation, never confirmed buyer intent: it is INFERRED, carries its rationale, confidence "
    "and the claims it cites, and `evidenceSourceCategoryCount` (distinct source types among those claims). "
)


def _int(name: str, description: str, required: bool = False) -> OpenApiParameter:
    return OpenApiParameter(name=name, description=description, required=required, type=OpenApiTypes.INT, location=OpenApiParameter.QUERY)


class SuggestionViewController:
    @staticmethod
    @extend_schema(
        summary="Get one suggestion",
        description=NOT_CONFIRMED + "Get one suggestion, with the ids of the claims it cites (`evidenceClaimIds`). "
        "Suggestions cannot be created or edited over HTTP.",
        parameters=[_int("suggestion_id", "Suggestion id", required=True), *SwaggerPage.get_parameters()],
        responses=SwaggerPage.response(description="The suggestion", response=SuggestionResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetSuggestionSerializer).validate
    def get(request: Request) -> Response:
        return SuggestionView().get_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="List suggestions",
        description=NOT_CONFIRMED + "List suggestions, newest first, a page at a time. Low-confidence suggestions are "
        "never hidden: every row has its confidence, and `min_confidence` is a filter you choose. A research gap "
        "(`suggestionType=RESEARCH_GAP`) says what is missing and why (for example identity not yet confirmed). "
        "Suggestions of a deactivated company are never returned (404 when company_id points at one). Sort with response "
        "field names (suggestionId, generatedAt, confidence, state, suggestionType); filter_key: state, suggestionType, "
        "verificationStatus, companyId, contactId.",
        parameters=[
            *SwaggerPage.get_all_parameters(filter_keys=["state", "suggestionType", "verificationStatus", "companyId", "contactId"]),
            _int("company_id", "Only suggestions for this company"), _int("contact_id", "Only suggestions about this contact"),
            _int("min_confidence", "Only suggestions with at least this confidence (0 to 100)"),
            OpenApiParameter(name="state", required=False, type=OpenApiTypes.STR, location=OpenApiParameter.QUERY,
                             enum=[state.value for state in SuggestionState]),
            OpenApiParameter(name="suggestion_type", required=False, type=OpenApiTypes.STR, location=OpenApiParameter.QUERY,
                             enum=[kind.value for kind in SuggestionType]),
            OpenApiParameter(name="verification_status", required=False, type=OpenApiTypes.STR, location=OpenApiParameter.QUERY,
                             enum=[status.value for status in VerificationStatus]),
        ],
        responses=SwaggerPage.response(description="A page of suggestions", response=SuggestionListResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetAllSuggestionsSerializer).validate
    def get_all(request: Request) -> Response:
        return SuggestionView().get_all_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Accept a suggestion as an action",
        description="Accept a suggestion (the UI's \"Use suggestion\"). Any signed-in person can. In one transaction this "
        "creates exactly one action recorded as created by you (assigned to nobody unless `assigned_to_id` is sent) and marks "
        "the suggestion ACCEPTED. 409 when its contact is marked do not contact. Optional overrides: `assigned_to_id`, "
        "`due_at`, `priority`, `title`, `message`. The action is a DRAFT unless both an assignee and a due time are "
        "known, otherwise OPEN. A suggestion can be decided once: accepting or dismissing it again is a 409. Later edits "
        "to the action never touch the suggestion. Nothing is sent.",
        request=AcceptSuggestionSerializer,
        responses=SwaggerPage.response(description="The suggestion and the action it created", response=AcceptSuggestionResponseSerializer),
    )
    @api_view(["PUT"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=AcceptSuggestionSerializer).validate
    def accept(request: Request) -> Response:
        return SuggestionView().accept_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Dismiss a suggestion with a reason",
        description="Dismiss a suggestion. Any signed-in person can. A `decision_reason` is required; it is stored with "
        "who dismissed it and when. A suggestion can be decided once (409 otherwise).",
        request=DismissSuggestionSerializer,
        responses=SwaggerPage.response(description="The dismissed suggestion", response=SuggestionResponseSerializer),
    )
    @api_view(["PUT"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=DismissSuggestionSerializer).validate
    def dismiss(request: Request) -> Response:
        return SuggestionView().dismiss_extract(params=request.params)
