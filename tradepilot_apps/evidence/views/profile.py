from rest_framework import status
from rest_framework.response import Response

from tradepilot_apps.common.common import Common
from tradepilot_apps.common.utils import Utils
from tradepilot_apps.evidence.dataclasses.request.get.profile import GetProfile
from tradepilot_apps.evidence.serializers.response.get.profile import ProfileResponseSerializer
from tradepilot_apps.evidence.services.profile_read import ProfileRead


class ProfileView:
    """The CRM-ready profile of a company. Read-only: values change only through EvidenceIntake and ProfileService."""

    def __init__(self) -> None:
        self.data_get = "Profile fetched"

    @Common(response_handler=ProfileResponseSerializer).exception_handler
    def get_extract(self, params: GetProfile) -> Response:
        return Response(
            status=status.HTTP_200_OK,
            data=Utils.success_response_data(message=self.data_get, data=ProfileRead.for_company(params.company_id)),
        )
