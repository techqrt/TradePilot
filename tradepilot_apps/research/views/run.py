import logging

from rest_framework import status
from rest_framework.response import Response

from tradepilot.constants import Constants
from tradepilot_apps.activity_log.signals import record_update
from tradepilot_apps.common.common import Common
from tradepilot_apps.common.exceptions import BusinessRuleError, ConflictError, NotFoundError
from tradepilot_apps.common.pagination import page_of
from tradepilot_apps.common.utils import Utils
from tradepilot_apps.companies.access import assert_can_edit
from tradepilot_apps.companies.models import Company
from tradepilot_apps.research.dataclasses.request.create.run import CreateRun
from tradepilot_apps.research.dataclasses.request.get.run import GetAllRuns, GetRun
from tradepilot_apps.research.dataclasses.request.update.run import CancelRun
from tradepilot_apps.research.models import ACTIVE_STATUSES, ResearchCriteria, ResearchRun, ResearchStep
from tradepilot_apps.research.providers.pricing import dollars
from tradepilot_apps.research.serializers.response.get.run import RunResponseSerializer
from tradepilot_apps.research.serializers.response.get_all.run import RunListResponseSerializer
from tradepilot_apps.research.services.costs import run_cost
from tradepilot_apps.research.services.runs import ResearchRuns
from tradepilot_apps.research.services.trigger import not_ready_reason
from tradepilot_apps.research.utils import RunUtils, StepUtils

logger = logging.getLogger(__name__)

NOT_FOUND = "Research run not found"


class RunView:
    """Asking for, watching and cancelling research runs. Logs ids only: never a company name, a stop reason's company data
    or the override reason a person typed."""

    def __init__(self) -> None:
        self.data_create = "Research run started"
        self.data_get = "Research run fetched"
        self.data_get_all = "Research runs fetched"
        self.data_cancel = "Research run cancelled"

    @Common(response_handler=RunResponseSerializer).exception_handler
    def create_extract(self, params: CreateRun) -> Response:
        company = Company.get(params.company_id, ["created_by_id", "owner_id"])
        if company is None:
            raise NotFoundError("Company not found")
        assert_can_edit(params.user_id, company["created_by_id"], company["owner_id"])
        if ResearchRun.objects.filter(company_id=params.company_id, status__in=ACTIVE_STATUSES).exists():
            raise ConflictError("A research run is already active for this company")
        reason = not_ready_reason(automatic=False)
        if reason:
            raise BusinessRuleError(f"Research cannot start now: {reason}")
        criteria = None
        if params.criteria_id is not None:
            criteria = ResearchCriteria.objects.filter(pk=params.criteria_id, is_active=True).first()
            if criteria is None:
                raise NotFoundError(Constants.criteria_not_found)
        run = ResearchRuns.start(params.company_id, params.user_id, identity_override_reason=params.identity_override_reason, criteria=criteria)
        if run is None:
            raise BusinessRuleError("No research run was started: a daily research limit has been reached")
        logger.info("Research run requested: run_id=%s company_id=%s by user_id=%s", run.run_id, params.company_id, params.user_id)
        return Response(status=status.HTTP_201_CREATED, data=Utils.success_response_data(message=self.data_create, data=self._detail(run.run_id)))

    @Common(response_handler=RunResponseSerializer).exception_handler
    def get_extract(self, params: GetRun) -> Response:
        data = self._detail(params.run_id)
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_get, data=data))

    @Common(response_handler=RunListResponseSerializer).exception_handler
    def get_all_extract(self, params: GetAllRuns) -> Response:
        if params.company_id is not None and Company.get(params.company_id, ["company_id"]) is None:
            raise NotFoundError("Company not found")
        mapper = RunUtils(columns_required=params.values_list)
        rows = ResearchRun.get_all(
            values=mapper.db_columns,
            ordering=mapper.ordering_for(params.sort_by, params.is_descending),
            filter_key=mapper.filter_column_for(params.filter_key),
            filter_value=params.filter_value,
            named_filters=params.named_filters,
            search_key=params.search_key,
            from_date=params.from_date,
            to_date=params.to_date,
        )
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_get_all, data=page_of(rows, mapper, params)))

    @Common(response_handler=RunResponseSerializer).exception_handler
    def cancel_extract(self, params: CancelRun) -> Response:
        row = ResearchRun.get(params.run_id, ["requested_by_id", "company__owner_id", "company__created_by_id", "status"])
        if row is None:
            raise NotFoundError(NOT_FOUND)
        # the person who asked for the run, or else the company's creator, as when starting one
        assert_can_edit(params.user_id, row["requested_by_id"] if params.user_id == row["requested_by_id"] else row["company__created_by_id"], row["company__owner_id"])
        if not ResearchRuns.cancel(params.run_id):
            raise ConflictError("This research run has already ended")
        record_update(ResearchRun, params.run_id, ["status", "stop_reason", "finished_at"])  # the change was a bulk update: no signal
        logger.info("Research run cancelled: run_id=%s by user_id=%s", params.run_id, params.user_id)
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_cancel, data=self._detail(params.run_id)))

    @staticmethod
    def _detail(run_id: int) -> dict:
        mapper = RunUtils(columns_required=[])
        row = ResearchRun.get(run_id, mapper.db_columns)
        if row is None:
            raise NotFoundError(NOT_FOUND)
        step_mapper = StepUtils(columns_required=[])
        steps = list(ResearchStep.objects.filter(run_id=run_id).order_by("position").values(*step_mapper.db_columns))
        cost = run_cost(run_id)
        data = mapper.mapper([row])[0]
        data["steps"] = step_mapper.mapper(steps)
        data["cost"] = {"estimatedUsd": dollars(cost.total_micros), "searches": cost.searches, "unpricedCalls": cost.unpriced_calls}
        return data
