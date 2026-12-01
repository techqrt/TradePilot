import logging

from rest_framework import status
from rest_framework.response import Response

from tradepilot_apps.accounts.models import User
from tradepilot_apps.common.common import Common
from tradepilot_apps.common.exceptions import NotFoundError
from tradepilot_apps.common.pagination import page_of
from tradepilot_apps.common.utils import Utils
from tradepilot_apps.scoring.dataclasses.request.get.scoring import GetAllConfigs, GetConfig
from tradepilot_apps.scoring.dataclasses.request.update.config import ActivateConfig
from tradepilot_apps.scoring.models import ScoringConfig
from tradepilot_apps.scoring.serializers.response.get.config import ConfigResponseSerializer
from tradepilot_apps.scoring.serializers.response.get_all.config import ConfigListResponseSerializer
from tradepilot_apps.scoring.utils import ConfigUtils

logger = logging.getLogger(__name__)

NOT_FOUND = "Scoring config not found"


class ConfigView:
    """Reading the scoring configs and activating one. A config is made as a DRAFT in the admin site; only an ADMIN can
    make it ACTIVE, and activating retires the one that was active."""

    def __init__(self) -> None:
        self.data_get = "Scoring config fetched"
        self.data_get_all = "Scoring configs fetched"
        self.data_activate = "Scoring config activated"

    @Common(response_handler=ConfigResponseSerializer).exception_handler
    def get_extract(self, params: GetConfig) -> Response:
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_get, data=self._detail(params.config_id)))

    @Common(response_handler=ConfigListResponseSerializer).exception_handler
    def get_all_extract(self, params: GetAllConfigs) -> Response:
        mapper = ConfigUtils(columns_required=params.values_list)
        rows = ScoringConfig.get_all(
            values=mapper.db_columns,
            ordering=mapper.ordering_for(params.sort_by, params.is_descending),
            filter_key=mapper.filter_column_for(params.filter_key),
            filter_value=params.filter_value,
            named_filters=params.named_filters,
        )
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_get_all, data=page_of(rows, mapper, params)))

    @Common(response_handler=ConfigResponseSerializer).exception_handler
    def activate_extract(self, params: ActivateConfig) -> Response:
        user = User.get_active(params.user_id) if params.user_id is not None else None
        config = ScoringConfig.activate(params.config_id, user)  # ForbiddenError / NotFoundError / BusinessRuleError say why
        logger.info("Scoring config activated: config_id=%s version=%s by user_id=%s", config.pk, config.version, params.user_id)
        return Response(status=status.HTTP_200_OK, data=Utils.success_response_data(message=self.data_activate, data=self._detail(config.pk)))

    @staticmethod
    def _detail(config_id: int) -> dict:
        mapper = ConfigUtils(columns_required=[])
        row = ScoringConfig.get(config_id, mapper.db_columns)
        if row is None:
            raise NotFoundError(NOT_FOUND)
        return mapper.mapper([row])[0]
