from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from tradepilot_apps.common.models import Channel, Priority
from tradepilot_apps.common.serializer_validations import SerializerValidations
from tradepilot_apps.common.serializers.response import EnvelopeSerializer
from tradepilot_apps.common.swagger import SwaggerPage
from tradepilot_apps.notes_actions.models.action import Action, ActionOutcome, ActionStatus, ActionType
from tradepilot_apps.notes_actions.serializers.request.create.action import CreateActionSerializer
from tradepilot_apps.notes_actions.serializers.request.delete.action import DeleteActionSerializer
from tradepilot_apps.notes_actions.serializers.request.get.action import GetActionSerializer, GetAllActionsSerializer
from tradepilot_apps.notes_actions.serializers.request.update.action import UpdateActionSerializer
from tradepilot_apps.notes_actions.serializers.request.update.action_send import SendActionSerializer
from tradepilot_apps.notes_actions.serializers.request.update.action_status import UpdateActionStatusSerializer
from tradepilot_apps.notes_actions.serializers.response.get.action import ActionResponseSerializer
from tradepilot_apps.notes_actions.serializers.response.get.action_count import ActionCountResponseSerializer
from tradepilot_apps.notes_actions.serializers.response.get_all.action import ActionListResponseSerializer
from tradepilot_apps.notes_actions.views.action import ActionView

CHANGE_RIGHT = "Only the action's creator, its assignee, a MANAGER or an ADMIN (403 otherwise)."


def _int(name: str, description: str, required: bool = False) -> OpenApiParameter:
    return OpenApiParameter(name=name, description=description, required=required, type=OpenApiTypes.INT, location=OpenApiParameter.QUERY)


def _choice(name: str, description: str, choices) -> OpenApiParameter:
    return OpenApiParameter(name=name, description=description, required=False, type=OpenApiTypes.STR,
                            location=OpenApiParameter.QUERY, enum=[choice.value for choice in choices])


def _time(name: str, description: str) -> OpenApiParameter:
    return OpenApiParameter(name=name, description=description, required=False, type=OpenApiTypes.DATETIME, location=OpenApiParameter.QUERY)


FILTERS = [
    _int("company_id", "Only actions of this company"), _int("contact_id", "Only actions about this contact"),
    OpenApiParameter(name="assigned_to", description="A user id, or `me` for the signed-in user", required=False,
                     type=OpenApiTypes.STR, location=OpenApiParameter.QUERY),
    _choice("status", "Only actions in this status", ActionStatus), _choice("priority", "Only this priority", Priority),
    _choice("action_type", "Only this type", ActionType), _choice("channel", "Only this channel", Channel),
    _choice("outcome", "Only this outcome", ActionOutcome),
    OpenApiParameter(name="due", required=False, type=OpenApiTypes.STR, location=OpenApiParameter.QUERY, enum=list(Action.DUE_FILTERS),
                     description="overdue, today or this_week (open and in-progress actions, in the server's time zone)"),
    _time("due_from", "Due on or after this time (ISO 8601); with `due_to` this is the calendar range, all statuses"),
    _time("due_to", "Due on or before this time (ISO 8601)"),
]
FILTER_KEYS = ["status", "priority", "actionType", "channel", "outcome", "companyId", "contactId", "assignedToId", "createdById", "origin"]


class ActionViewController:
    @staticmethod
    @extend_schema(
        summary="Create an action or log an activity",
        description="Create an action (the UI's follow-up). `status` is DRAFT (the default, \"save draft\"), OPEN (scheduled: "
        "needs `assigned_to_id` and `due_at`) or DONE (\"log activity\": something that already happened; needs an "
        "`outcome`, the title may be left out, the assignee defaults to you and `completed_at` to now). The channel "
        "follows the type for EMAIL, CALL and MEETING. Quotation value and currency belong only to SEND_QUOTATION. "
        "The creator is the signed-in user. **Nothing is sent**: a message is a draft a person sends elsewhere.",
        request=CreateActionSerializer,
        responses=SwaggerPage.response(description="The created action", success=201, response=ActionResponseSerializer),
    )
    @api_view(["POST"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=CreateActionSerializer).validate
    def create(request: Request) -> Response:
        return ActionView().create_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Update an action",
        description=f"Change an action's details. {CHANGE_RIGHT} Send only what changes: a field set to null is cleared "
        "(where it may be empty); the title, type and priority cannot be cleared. The status changes only through "
        "`update_status`."
        " Optional `expected_updated_at` (the `updatedAt` you read, sent back unchanged): 409 and nothing saved if the record changed since.",
        request=UpdateActionSerializer,
        responses=SwaggerPage.response(description="The updated action", response=ActionResponseSerializer),
    )
    @api_view(["PUT"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=UpdateActionSerializer).validate
    def update(request: Request) -> Response:
        return ActionView().update_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Move an action to another status",
        description=f"Move an action along the allowed table. {CHANGE_RIGHT} DRAFT to OPEN or CANCELLED; OPEN to "
        "IN_PROGRESS, DONE or CANCELLED; IN_PROGRESS to DONE or CANCELLED; DONE or CANCELLED back to OPEN. Anything else "
        "is a 409. OPEN needs an assignee and a due time (sent here or already set). DONE needs an outcome "
        "(NOT_APPLICABLE when there was no touchpoint) and stamps `completedAt`. Reopening needs a reason in `outcome_note`."
        " Optional `expected_updated_at` (the `updatedAt` you read, sent back unchanged): 409 and nothing saved if the record changed since.",
        request=UpdateActionStatusSerializer,
        responses=SwaggerPage.response(description="The action after the move", response=ActionResponseSerializer),
    )
    @api_view(["PUT"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=UpdateActionStatusSerializer).validate
    def update_status(request: Request) -> Response:
        return ActionView().update_status_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Send an email follow-up",
        description=f"Email an OPEN or IN_PROGRESS action whose channel is EMAIL to its contact, then mark it DONE with outcome "
        f"NO_RESPONSE (sent, waiting for a reply), `completedAt` and `sentAt` now and `closedById` the sender. {CHANGE_RIGHT} "
        "From the server's EMAIL_FROM, Reply-To the signed-in person, plain text: the subject and message exactly as written. "
        "409 when it is not open or in progress, not an email action, has no active contact of the company with an email, the "
        "contact is marked do not contact, or the subject or message is empty (or the subject has a line break). 503 when email "
        "is not set up or the mail server refuses: nothing changes and it can be sent again. Log a reply later as a new activity."
        " Optional `expected_updated_at` (the `updatedAt` you read, sent back unchanged): 409 and nothing sent if the record changed since.",
        request=SendActionSerializer,
        responses=SwaggerPage.response(description="The action after sending", response=ActionResponseSerializer),
    )
    @api_view(["PUT"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=SendActionSerializer).validate
    def send(request: Request) -> Response:
        return ActionView().send_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Delete an action",
        description=f"Deactivate an action (soft delete; the row stays for audit). {CHANGE_RIGHT}",
        parameters=[_int("action_id", "Action id", required=True)],
        responses=SwaggerPage.response(description="Action deactivated", response=EnvelopeSerializer),
    )
    @api_view(["DELETE"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=DeleteActionSerializer).validate
    def delete(request: Request) -> Response:
        return ActionView().delete_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Get one action",
        description="Get one action. `isOverdue` is computed on read. Use `values` to pick fields.",
        parameters=[_int("action_id", "Action id", required=True), *SwaggerPage.get_parameters()],
        responses=SwaggerPage.response(description="The action", response=ActionResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetActionSerializer).validate
    def get(request: Request) -> Response:
        return ActionView().get_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="List actions",
        description="List actions, newest first (sort with `sort_by=dueAt` for a to-do order), a page at a time. Filters "
        "combine. `due` is overdue, today or this_week and looks at open and in-progress actions; `due_from` / `due_to` "
        "(ISO 8601, both ends included) are the calendar range and cover every status. Actions of a deactivated "
        "company are never returned (404 when company_id points at one). Sort with response field names (actionId, "
        "dueAt, createdAt, updatedAt, priority, status, completedAt); filter_key: " + ", ".join(FILTER_KEYS) + ".",
        parameters=[*SwaggerPage.get_all_parameters(filter_keys=FILTER_KEYS), *FILTERS],
        responses=SwaggerPage.response(description="A page of actions", response=ActionListResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetAllActionsSerializer).validate
    def get_all(request: Request) -> Response:
        return ActionView().get_all_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Count actions for the same filters",
        description="How many actions match the same filters as the list: the total, the number per status "
        "(`byStatus`, every status present) and how many are overdue. For badges and dashboards.",
        parameters=[*FILTERS, OpenApiParameter(name="search_key", required=False, type=OpenApiTypes.STR, location=OpenApiParameter.QUERY)],
        responses=SwaggerPage.response(description="The counts", response=ActionCountResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetAllActionsSerializer).validate
    def count(request: Request) -> Response:
        return ActionView().count_extract(params=request.params)
