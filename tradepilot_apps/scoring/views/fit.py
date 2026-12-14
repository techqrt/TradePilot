import logging

from rest_framework import status
from rest_framework.response import Response

from tradepilot_apps.accounts.models import User
from tradepilot_apps.common.common import Common
from tradepilot_apps.common.exceptions import NotFoundError
from tradepilot_apps.common.pagination import page_of
from tradepilot_apps.common.utils import Utils
from tradepilot_apps.companies.access import assert_can_edit
from tradepilot_apps.companies.models import Company
from tradepilot_apps.evidence.models import EvidenceClaim
from tradepilot_apps.scoring.dataclasses.request.create.fit_score import CreateFitScore
from tradepilot_apps.scoring.dataclasses.request.get.fit import GetAllFitScores, GetFitConfig
from tradepilot_apps.scoring.dataclasses.request.update.fit_config import ActivateFitConfig
from tradepilot_apps.scoring.models import FitConfig, FitScore, FitScoreComponent
from tradepilot_apps.scoring.serializers.response.get.fit import FitConfigResponseSerializer, FitScoreResponseSerializer
from tradepilot_apps.scoring.serializers.response.get_all.fit import FitScoreListResponseSerializer
from tradepilot_apps.scoring.services.fit_engine import FitEngine
from tradepilot_apps.scoring.utils import FitConfigUtils, FitScoreUtils

logger = logging.getLogger(__name__)


class FitView:
    """The commercial-fit score: reading the rules, activating a config (ADMIN), scoring a company on request and reading the
    history. A fit score is never edited or deleted. Logs ids only."""

    def __init__(self) -> None:
        self.data_config = "Fit config fetched"
        self.data_activate = "Fit config activated"
        self.data_create = "Company fit-scored"
        self.data_get_all = "Fit scores fetched"

    @Common(response_handler=FitConfigResponseSerializer).exception_handler
    def config_get_extract(self, params: GetFitConfig) -> Response:
        config_id = params.fit_config_id
        if config_id is None:
            active = FitConfig.get_active()
            if active is None:
                raise NotFoundError("No fit config is ACTIVE")
            config_id = active.pk
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_config, data=self._config(config_id)))

    @Common(response_handler=FitConfigResponseSerializer).exception_handler
    def config_activate_extract(self, params: ActivateFitConfig) -> Response:
        user = User.get_active(params.user_id) if params.user_id is not None else None
        config = FitConfig.activate(params.fit_config_id, user)  # ForbiddenError / NotFoundError / BusinessRuleError say why
        logger.info("Fit config activated: fit_config_id=%s version=%s by user_id=%s", config.pk, config.version, params.user_id)
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_activate, data=self._config(config.pk)))

    @Common(response_handler=FitScoreResponseSerializer).exception_handler
    def score_create_extract(self, params: CreateFitScore) -> Response:
        company = Company.get(params.company_id, ["created_by_id", "owner_id"])
        if company is None:
            raise NotFoundError("Company not found")
        assert_can_edit(params.user_id, company["created_by_id"], company["owner_id"])
        score = FitEngine.score_company(params.company_id, User.get_active(params.user_id))  # 409 when no config is ACTIVE
        logger.info("Company fit-scored: fit_score_id=%s company_id=%s by user_id=%s", score.pk, params.company_id, params.user_id)
        return Response(status=status.HTTP_201_CREATED, data=Utils.success_response_data(message=self.data_create, data=self._score(score.pk)))

    @Common(response_handler=FitScoreListResponseSerializer).exception_handler
    def score_get_all_extract(self, params: GetAllFitScores) -> Response:
        if params.company_id is not None and Company.get(params.company_id, ["company_id"]) is None:
            raise NotFoundError("Company not found")
        mapper = FitScoreUtils(columns_required=params.values_list)
        rows = FitScore.get_all(
            values=mapper.db_columns,
            ordering=mapper.ordering_for(params.sort_by, params.is_descending),
            filter_key=mapper.filter_column_for(params.filter_key),
            filter_value=params.filter_value,
            named_filters=params.named_filters,
        )
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_get_all, data=page_of(rows, mapper, params)))

    @staticmethod
    def _config(fit_config_id: int) -> dict:
        mapper = FitConfigUtils(columns_required=[])
        row = FitConfig.get(fit_config_id, mapper.db_columns)
        if row is None:
            raise NotFoundError("Fit config not found")
        return mapper.mapper([row])[0]

    @staticmethod
    def _score(fit_score_id: int) -> dict:
        mapper = FitScoreUtils(columns_required=[])
        row = FitScore.get(fit_score_id, mapper.db_columns)
        if row is None:
            raise NotFoundError("Fit score not found")
        data = mapper.mapper([row])[0]
        # A claim whose source was marked RESTRICTED after the score was made is not named, as everywhere else.
        visible: dict[int, list[int]] = {}
        pairs = EvidenceClaim.visible(False).filter(fit_components__score_id=fit_score_id).order_by("pk").values_list("fit_components", "pk")
        for component_id, claim_id in pairs:
            visible.setdefault(component_id, []).append(claim_id)
        data["components"] = [
            {
                "criterion": component.criterion, "value": component.value,
                "insufficientDataReason": component.insufficient_data_reason, "rationale": component.rationale,
                "weightUsed": float(component.weight_used) if component.weight_used is not None else None,
                "evidenceClaimIds": visible.get(component.pk, []),
            }
            for component in FitScoreComponent.objects.filter(score_id=fit_score_id).order_by("criterion")
        ]
        return data
