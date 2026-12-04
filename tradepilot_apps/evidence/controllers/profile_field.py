from drf_spectacular.utils import extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from tradepilot_apps.common.serializer_validations import SerializerValidations
from tradepilot_apps.common.swagger import SwaggerPage
from tradepilot_apps.evidence.serializers.request.update.profile_field import (
    ClearProfileFieldSerializer,
    UpdateProfileFieldSerializer,
)
from tradepilot_apps.evidence.serializers.response.get.profile_field import ProfileFieldResponseSerializer
from tradepilot_apps.evidence.views.profile_field import ProfileFieldView


class ProfileFieldViewController:
    @staticmethod
    @extend_schema(
        summary="Set a sales-owned profile field",
        description="Set a sales-owned profile field (Opportunity Stage, Value, Probability, Expected Order Date, PO "
        "Status, First Order Value, Repeat Order Potential, Customer Status, Negotiation Status ...) by `field_key`. "
        "The change becomes a USER_PROVIDED claim attributed to the signed-in person; earlier claims are replaced as "
        "the current value but stay as history. `value` is checked against the dictionary row (data type, allowed "
        "values) and must not be null (use clear). Opportunity Stage must be Research, Contacted, Qualified, Quotation, "
        "Negotiation, Won or Lost; Probability 0 to 100; Opportunity Value and First Order Value 0 or more, under one "
        "trillion, at most 2 decimals (400 otherwise). Allowed for the company's creator, its sales owner, a MANAGER or an "
        "ADMIN (403 otherwise). Only sales-owned fields (403 for any other); Sales Owner is the company's owner and "
        "is changed with `companies/company/update` (409). Returns the field as `profile/get` shows it.",
        request=UpdateProfileFieldSerializer,
        responses=SwaggerPage.response(description="The field after the change", response=ProfileFieldResponseSerializer),
    )
    @api_view(["PUT"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=UpdateProfileFieldSerializer).validate
    def update(request: Request) -> Response:
        return ProfileFieldView().update_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Clear a sales-owned profile field",
        description="Empty a sales-owned profile field. A person records that the field is now empty: the history "
        "stays and the field shows no value. Same access rules as update. A field with no value is a 409.",
        request=ClearProfileFieldSerializer,
        responses=SwaggerPage.response(description="The field after the change", response=ProfileFieldResponseSerializer),
    )
    @api_view(["PUT"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=ClearProfileFieldSerializer).validate
    def clear(request: Request) -> Response:
        return ProfileFieldView().clear_extract(params=request.params)
