from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from tradepilot_apps.accounts.permissions import IsManagerOrAdminRole
from tradepilot_apps.common.serializer_validations import SerializerValidations
from tradepilot_apps.common.serializers.response import EnvelopeSerializer
from tradepilot_apps.common.swagger import SwaggerPage
from tradepilot_apps.tanshu.serializers.request.create.capability import CreateCapabilitySerializer
from tradepilot_apps.tanshu.serializers.request.delete.capability import DeleteCapabilitySerializer
from tradepilot_apps.tanshu.serializers.request.get.capability import GetAllCapabilitiesSerializer, GetCapabilitySerializer
from tradepilot_apps.tanshu.serializers.request.update.capability import UpdateCapabilitySerializer
from tradepilot_apps.tanshu.serializers.response.get.capability import CapabilityResponseSerializer
from tradepilot_apps.tanshu.serializers.response.get_all.capability import CapabilityListResponseSerializer
from tradepilot_apps.tanshu.views.capability import CapabilityView

CAPABILITY_ID = OpenApiParameter(name="capability_id", description="Capability id", required=True, type=OpenApiTypes.INT,
                                 location=OpenApiParameter.QUERY)
EDITORS = "MANAGER or ADMIN only."


class CapabilityViewController:
    @staticmethod
    @extend_schema(
        summary="Add a Tanshu capability (MANAGER or ADMIN)",
        description=f"Add something Tanshu can supply. {EDITORS} Category and product name are required. A price needs a currency; "
        "a low value cannot be above the high one. Research compares a company's product categories with the words of the category, "
        "product name and description, so write them descriptively.",
        request=CreateCapabilitySerializer,
        responses=SwaggerPage.response(description="The new capability", response=CapabilityResponseSerializer, success=201),
    )
    @api_view(["POST"])
    @permission_classes([IsManagerOrAdminRole])
    @SerializerValidations(serializer=CreateCapabilitySerializer).validate
    def create(request: Request) -> Response:
        return CapabilityView().create_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Update a Tanshu capability (MANAGER or ADMIN)",
        description=f"Change a capability. {EDITORS} Send only what changes; send [] to clear a list.",
        request=UpdateCapabilitySerializer,
        responses=SwaggerPage.response(description="The updated capability", response=CapabilityResponseSerializer),
    )
    @api_view(["PUT"])
    @permission_classes([IsManagerOrAdminRole])
    @SerializerValidations(serializer=UpdateCapabilitySerializer).validate
    def update(request: Request) -> Response:
        return CapabilityView().update_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Delete a Tanshu capability (MANAGER or ADMIN)",
        description=f"Deactivate a capability. {EDITORS} It leaves every list; recommendations already made keep pointing at it.",
        parameters=[CAPABILITY_ID],
        responses=SwaggerPage.response(description="Capability deactivated", response=EnvelopeSerializer),
    )
    @api_view(["DELETE"])
    @permission_classes([IsManagerOrAdminRole])
    @SerializerValidations(serializer=DeleteCapabilitySerializer).validate
    def delete(request: Request) -> Response:
        return CapabilityView().delete_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Get one Tanshu capability",
        description="One active capability. Any signed-in user. Use `values` to pick fields.",
        parameters=[CAPABILITY_ID, *SwaggerPage.get_parameters()],
        responses=SwaggerPage.response(description="The capability", response=CapabilityResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetCapabilitySerializer).validate
    def get(request: Request) -> Response:
        return CapabilityView().get_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="List Tanshu capabilities",
        description="Active capabilities, by category then product. Any signed-in user. `search_key` looks at the product name, the "
        "category and the description; `category` filters by one category (any letter case). Sort with response field names.",
        parameters=[*SwaggerPage.get_all_parameters(filter_keys=["category"]),
                    OpenApiParameter(name="category", required=False, type=OpenApiTypes.STR, location=OpenApiParameter.QUERY)],
        responses=SwaggerPage.response(description="A page of capabilities", response=CapabilityListResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetAllCapabilitiesSerializer).validate
    def get_all(request: Request) -> Response:
        return CapabilityView().get_all_extract(params=request.params)
