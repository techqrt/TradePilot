from drf_spectacular.utils import extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from tradepilot_apps.accounts.permissions import IsManagerOrAdminRole
from tradepilot_apps.common.serializer_validations import SerializerValidations
from tradepilot_apps.common.swagger import SwaggerPage
from tradepilot_apps.tanshu.serializers.request.get.capability import GetProfileSerializer
from tradepilot_apps.tanshu.serializers.request.update.capability import UpdateProfileSerializer
from tradepilot_apps.tanshu.serializers.response.get.profile import TanshuProfileResponseSerializer
from tradepilot_apps.tanshu.views.profile import ProfileView


class ProfileViewController:
    @staticmethod
    @extend_schema(
        summary="Get the Tanshu company profile",
        description="What Tanshu says about itself. Any signed-in user. Empty until first saved.",
        parameters=[*SwaggerPage.get_parameters()],
        responses=SwaggerPage.response(description="The profile", response=TanshuProfileResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetProfileSerializer).validate
    def get(request: Request) -> Response:
        return ProfileView().get_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Save the Tanshu company profile (MANAGER or ADMIN)",
        description="Save the one company profile. MANAGER or ADMIN only. Send only what changes; the first save creates it. "
        "There is no draft state: what is saved is what everyone sees.",
        request=UpdateProfileSerializer,
        responses=SwaggerPage.response(description="The saved profile", response=TanshuProfileResponseSerializer),
    )
    @api_view(["PUT"])
    @permission_classes([IsManagerOrAdminRole])
    @SerializerValidations(serializer=UpdateProfileSerializer).validate
    def update(request: Request) -> Response:
        return ProfileView().update_extract(params=request.params)
