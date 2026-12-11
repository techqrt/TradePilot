import logging

from django.db import transaction
from rest_framework import status
from rest_framework.response import Response

from tradepilot_apps.accounts.models import User
from tradepilot_apps.common.common import Common
from tradepilot_apps.common.exceptions import NotFoundError
from tradepilot_apps.common.pagination import page_of
from tradepilot_apps.common.serializers.response import EnvelopeSerializer
from tradepilot_apps.common.utils import Utils
from tradepilot_apps.companies.models import Company
from tradepilot_apps.notes_actions.dataclasses.request.create.action import CreateAction
from tradepilot_apps.notes_actions.dataclasses.request.delete.action import DeleteAction
from tradepilot_apps.notes_actions.dataclasses.request.get.action import GetAction, GetAllActions
from tradepilot_apps.notes_actions.dataclasses.request.update.action import UpdateAction
from tradepilot_apps.notes_actions.dataclasses.request.update.action_send import SendAction
from tradepilot_apps.notes_actions.dataclasses.request.update.action_status import UpdateActionStatus
from tradepilot_apps.notes_actions.models import Action
from tradepilot_apps.notes_actions.models.action import ActionStatus
from tradepilot_apps.notes_actions.serializers.response.get.action import ActionResponseSerializer
from tradepilot_apps.notes_actions.serializers.response.get.action_count import ActionCountResponseSerializer
from tradepilot_apps.notes_actions.serializers.response.get_all.action import ActionListResponseSerializer
from tradepilot_apps.notes_actions.services.follow_up_email import FollowUpEmail
from tradepilot_apps.notes_actions.utils import ActionUtils

logger = logging.getLogger(__name__)


class ActionView:
    """An action is a plan or a record kept by a person. Only `send` sends anything (an email follow-up, through the
    configured mail server); nothing tracks an open or a reply. Subjects, messages and notes can hold personal data, so
    this class logs ids and field names only."""

    def __init__(self) -> None:
        self.data_create = "Action created"
        self.data_logged = "Activity logged"
        self.data_update = "Action updated"
        self.data_status = "Action status changed"
        self.data_sent = "Follow-up sent"
        self.data_delete = "Action deleted"
        self.data_get = "Action fetched"
        self.data_get_all = "Actions fetched"
        self.data_count = "Actions counted"
        self.data_no_match = "Action not found"

    @Common(response_handler=ActionResponseSerializer).exception_handler
    def create_extract(self, params: CreateAction) -> Response:
        Company.get_active(params.company_id)
        optional = params.optional_fields
        if params.status == ActionStatus.DONE:  # "Log activity": one DONE action, not a second table
            outcome = optional.pop("outcome")
            action = Action.log_activity(
                params.company_id, params.action_type, outcome, params.user_id, title=params.title,
                completed_at=params.completed_at, **optional,
            )
            message = self.data_logged
        else:
            action = Action.create(
                params.company_id, params.title, params.action_type, params.user_id, status=params.status, **optional
            )
            message = self.data_create
        logger.info(
            "Action created: action_id=%s company_id=%s type=%s status=%s by user_id=%s",
            action.action_id, params.company_id, params.action_type, action.status, params.user_id,
        )
        return Response(
            status=status.HTTP_201_CREATED, data=Utils.success_response_data(message=message, data=self._row(action.action_id))
        )

    @Common(response_handler=ActionResponseSerializer).exception_handler
    def update_extract(self, params: UpdateAction) -> Response:
        with transaction.atomic():
            Action.update(params.action_id, params.fields, User.get_active(params.user_id), expected_updated_at=params.expected_updated_at)
        logger.info("Action updated: action_id=%s fields=%s by user_id=%s", params.action_id, sorted(params.fields), params.user_id)
        return Response(
            status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_update, data=self._row(params.action_id))
        )

    @Common(response_handler=ActionResponseSerializer).exception_handler
    def update_status_extract(self, params: UpdateActionStatus) -> Response:
        action = Action.transition(
            params.action_id, params.status, User.get_active(params.user_id), outcome=params.outcome,
            outcome_note=params.outcome_note, response_sentiment=params.response_sentiment,
            assigned_to_id=params.assigned_to_id, due_at=params.due_at, expected_updated_at=params.expected_updated_at,
        )
        logger.info("Action status changed: action_id=%s to=%s by user_id=%s", action.action_id, action.status, params.user_id)
        return Response(
            status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_status, data=self._row(action.action_id))
        )

    @Common(response_handler=ActionResponseSerializer).exception_handler
    def send_extract(self, params: SendAction) -> Response:
        action = Action.send(
            params.action_id, User.get_active(params.user_id), FollowUpEmail.deliver, expected_updated_at=params.expected_updated_at,
        )
        logger.info("Follow-up sent by email: action_id=%s by user_id=%s", action.action_id, params.user_id)
        return Response(
            status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_sent, data=self._row(action.action_id))
        )

    @Common(response_handler=EnvelopeSerializer).exception_handler
    def delete_extract(self, params: DeleteAction) -> Response:
        Action.remove(params.action_id, User.get_active(params.user_id))
        logger.info("Action deactivated: action_id=%s by user_id=%s", params.action_id, params.user_id)
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_delete))

    @Common(response_handler=ActionResponseSerializer).exception_handler
    def get_extract(self, params: GetAction) -> Response:
        mapper = ActionUtils(columns_required=params.values_list)
        row = Action.get(params.action_id, mapper.db_columns)
        if row is None:
            raise NotFoundError(self.data_no_match)
        return Response(
            status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_get, data=mapper.mapper([row])[0])
        )

    @Common(response_handler=ActionListResponseSerializer).exception_handler
    def get_all_extract(self, params: GetAllActions) -> Response:
        self._check_scope(params)
        mapper = ActionUtils(columns_required=params.values_list)
        rows = Action.get_all(values=mapper.db_columns, ordering=mapper.ordering_for(params.sort_by, params.is_descending),
                              **self._filters(params, mapper))
        return Response(
            status=status.HTTP_200_OK,
            data=Utils.success_response_data(message=self.data_get_all, data=page_of(rows, mapper, params)),
        )

    @Common(response_handler=ActionCountResponseSerializer).exception_handler
    def count_extract(self, params: GetAllActions) -> Response:
        self._check_scope(params)
        counts = Action.count(**self._filters(params, ActionUtils()))
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_count, data=counts))

    @staticmethod
    def _filters(params: GetAllActions, mapper: ActionUtils) -> dict:
        return {
            "filter_key": mapper.filter_column_for(params.filter_key), "filter_value": params.filter_value,
            "search_key": params.search_key, "from_date": params.from_date, "to_date": params.to_date,
            "named_filters": params.named_filters, "due": params.due, "due_from": params.due_from, "due_to": params.due_to,
        }

    @staticmethod
    def _check_scope(params: GetAllActions) -> None:
        if params.company_id is not None and Company.get(params.company_id, ["company_id"]) is None:
            raise NotFoundError("Company not found")

    @staticmethod
    def _row(action_id: int) -> dict:
        mapper = ActionUtils()
        return mapper.mapper([Action.get(action_id, mapper.db_columns)])[0]
