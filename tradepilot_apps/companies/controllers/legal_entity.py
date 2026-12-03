from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from tradepilot_apps.common.serializer_validations import SerializerValidations
from tradepilot_apps.common.swagger import SwaggerPage
from tradepilot_apps.companies.serializers.request.get.legal_entity import GetCompanyLegalEntitiesSerializer, GetRegistryDataSerializer
from tradepilot_apps.companies.serializers.response.get.legal_entity import LegalEntitiesResponseSerializer, RegistryDataResponseSerializer
from tradepilot_apps.companies.views.legal_entity import LegalEntityView


def query(name: str, description: str, required: bool = True, kind=OpenApiTypes.INT) -> OpenApiParameter:
    return OpenApiParameter(name=name, description=description, required=required, type=kind, location=OpenApiParameter.QUERY)


class LegalEntityViewController:
    @staticmethod
    @extend_schema(
        summary="List a company's legal entities",
        description="The registered entities linked to a company (candidates and a person's primary one), their parents, and which "
        "GLEIF datasets are stored for each, with how complete they are. Datasets arrive in the background, so isComplete can be false.",
        parameters=[query("company_id", "Company id")],
        responses=SwaggerPage.response(description="The company's legal entities", response=LegalEntitiesResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetCompanyLegalEntitiesSerializer).validate
    def get(request: Request) -> Response:
        return LegalEntityView().get_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Read stored GLEIF data",
        description="One stored page of one GLEIF dataset, exactly as GLEIF returned it (public data, CC0). The dataset names come "
        "from the legal entity list. 404 when the entity is not this company's or the page is not stored.",
        parameters=[query("company_id", "Company id"), query("legal_entity_id", "Legal entity id"),
                    query("dataset", "Dataset name", kind=OpenApiTypes.STR), query("page", "Page number, from 1", required=False)],
        responses=SwaggerPage.response(description="One page of registry data", response=RegistryDataResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetRegistryDataSerializer).validate
    def data(request: Request) -> Response:
        return LegalEntityView().data_extract(params=request.params)
