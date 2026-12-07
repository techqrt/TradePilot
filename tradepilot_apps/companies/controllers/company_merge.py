from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.request import Request
from rest_framework.response import Response

from tradepilot_apps.accounts.permissions import IsManagerOrAdminRole
from tradepilot_apps.common.serializer_validations import SerializerValidations
from tradepilot_apps.common.swagger import SwaggerPage
from tradepilot_apps.companies.serializers.request.get.company_merge import PreviewMergeSerializer
from tradepilot_apps.companies.serializers.request.update.company_merge import MergeCompaniesSerializer
from tradepilot_apps.companies.serializers.response.get.company_merge import CompanyMergeResponseSerializer
from tradepilot_apps.companies.views.company_merge import CompanyMergeView


def query(name: str, description: str) -> OpenApiParameter:
    return OpenApiParameter(name=name, description=description, required=True, type=OpenApiTypes.INT, location=OpenApiParameter.QUERY)


RULES = (
    "Contacts, follow-ups and notes move to the survivor. A contact whose email the survivor already has stays behind (its follow-ups "
    "and notes go to the survivor's contact, and a do-not-contact flag is carried over). Notes tied to evidence stay behind, with "
    "their whole reply thread. The other name is saved as an alias. Everything resting on evidence stays with the hidden record. "
    "The survivor's own values are not changed."
)


class CompanyMergeViewController:
    @staticmethod
    @extend_schema(
        summary="Preview merging two companies",
        description=f"Shows what a merge would move or leave behind, and anything blocking it, without changing anything. {RULES} "
        "MANAGER or ADMIN only.",
        parameters=[query("survivor_id", "The company that stays"), query("duplicate_id", "The company that is hidden")],
        responses=SwaggerPage.response(description="What a merge would do", response=CompanyMergeResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsManagerOrAdminRole])
    @SerializerValidations(serializer=PreviewMergeSerializer).validate
    def preview(request: Request) -> Response:
        return CompanyMergeView().preview_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Merge a duplicate company into another",
        description=f"The duplicate is hidden and marked as merged into the survivor. It cannot be restored: there is no undo. {RULES} "
        "409 when both ids are the same, either company was already merged, or a research run is in progress for either (cancel it "
        "first). MANAGER or ADMIN only.",
        request=MergeCompaniesSerializer,
        responses=SwaggerPage.response(description="What was moved", response=CompanyMergeResponseSerializer),
    )
    @api_view(["PUT"])
    @permission_classes([IsManagerOrAdminRole])
    @SerializerValidations(serializer=MergeCompaniesSerializer).validate
    def merge(request: Request) -> Response:
        return CompanyMergeView().merge_extract(params=request.params)
