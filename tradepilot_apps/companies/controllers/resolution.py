from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from tradepilot_apps.common.serializer_validations import SerializerValidations
from tradepilot_apps.common.swagger import SwaggerPage
from tradepilot_apps.companies.serializers.request.get.resolution import GetAllCompanyLinksSerializer, GetAllResolutionSerializer
from tradepilot_apps.companies.serializers.request.update.legal_entity import DecideLegalEntitySerializer, LookupLegalEntitySerializer
from tradepilot_apps.companies.serializers.response.get.legal_entity import LegalEntitiesResponseSerializer
from tradepilot_apps.companies.serializers.response.get_all.resolution import (
    AliasListResponseSerializer, RelationshipListResponseSerializer, ResolutionListResponseSerializer,
)
from tradepilot_apps.companies.services.resolution import STATES
from tradepilot_apps.companies.views.resolution import ResolutionView


def query(name: str, description: str, required: bool = False, kind=OpenApiTypes.STR, enum=None) -> OpenApiParameter:
    return OpenApiParameter(name=name, description=description, required=required, type=kind, enum=enum, location=OpenApiParameter.QUERY)


COMPANY_ID = query("company_id", "Company id", required=True, kind=OpenApiTypes.INT)
WHO = "The company's creator, its sales owner, a MANAGER or an ADMIN."


class ResolutionViewController:
    @staticmethod
    @extend_schema(
        summary="List companies and where their identity stands",
        description="Every active company. `state`: RESOLVED (a legal entity is confirmed, or identity confidence reached the "
        "threshold), NEEDS_REVIEW (there are candidates to look at) or NO_CANDIDATES. Imported companies show the row number, and "
        "the file name to the uploader, a MANAGER or an ADMIN. `search_key` looks at the name, domain and aliases. `sort_by`: "
        "displayName, createdAt, candidateCount or identityConfidence. `filter_key` is not used here. Any signed-in user.",
        parameters=[*SwaggerPage.get_all_parameters(filter_keys=[]), query("state", "One state", enum=list(STATES)),
                    query("country_code", "Only this country (two letters)"),
                    query("owner_id", "Only companies of this sales owner", kind=OpenApiTypes.INT)],
        responses=SwaggerPage.response(description="A page of companies", response=ResolutionListResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetAllResolutionSerializer).validate
    def get_all(request: Request) -> Response:
        return ResolutionView().get_all_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Confirm a company's legal entity",
        description="A person says this entity is the company. It becomes the only PRIMARY link (a previous one returns to "
        "CANDIDATE), identity confidence rises to the threshold and is marked resolved. Nothing is copied into the profile: the "
        f"next research run or lookup does that, and values already taken from another entity are not removed. {WHO}",
        request=DecideLegalEntitySerializer,
        responses=SwaggerPage.response(description="The company's legal entities", response=LegalEntitiesResponseSerializer),
    )
    @api_view(["PUT"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=DecideLegalEntitySerializer).validate
    def confirm(request: Request) -> Response:
        return ResolutionView().confirm_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Reject a legal entity candidate",
        description="A person says this entity is not the company; it is not proposed again. Rejecting the confirmed one also "
        f"clears the identity confidence. Values already taken from it stay in the profile. {WHO}",
        request=DecideLegalEntitySerializer,
        responses=SwaggerPage.response(description="The company's legal entities", response=LegalEntitiesResponseSerializer),
    )
    @api_view(["PUT"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=DecideLegalEntitySerializer).validate
    def reject(request: Request) -> Response:
        return ResolutionView().reject_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Ask GLEIF about one company",
        description="Searches GLEIF for the company's name without a research run: free, no AI. Matches are stored as candidates "
        "under the same rules as research (exactly one active match in the known country fills the legal name and LEI, still "
        "unconfirmed). 409 when GLEIF is switched off or the name is too short; 503 when GLEIF cannot be asked right now. "
        f"Takes a few seconds. {WHO}",
        request=LookupLegalEntitySerializer,
        responses=SwaggerPage.response(description="The company's legal entities", response=LegalEntitiesResponseSerializer),
    )
    @api_view(["PUT"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=LookupLegalEntitySerializer).validate
    def lookup(request: Request) -> Response:
        return ResolutionView().lookup_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="List a company's other names",
        description="Aliases: legal, trading, former and brand names, domains and handles. `search_key` looks in the value. Rows "
        "resting only on restricted evidence are left out. Any signed-in user.",
        parameters=[COMPANY_ID, *SwaggerPage.get_all_parameters(filter_keys=["aliasType", "verificationStatus"])],
        responses=SwaggerPage.response(description="A page of aliases", response=AliasListResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetAllCompanyLinksSerializer).validate
    def aliases(request: Request) -> Response:
        return ResolutionView().aliases_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="List a company's relationships",
        description="Parents, brands, customers, suppliers, retail partners and so on, recorded on this company (OUTGOING) or on "
        "another that points at it (INCOMING). Read `relationshipType` from the side of `companyId`. Rows resting only on "
        "restricted evidence, or involving a deleted company, are left out. Registry parents are in `legal_entity/get`. Any "
        "signed-in user.",
        parameters=[COMPANY_ID, *SwaggerPage.get_all_parameters(filter_keys=["relationshipType", "channelScope", "verificationStatus"])],
        responses=SwaggerPage.response(description="A page of relationships", response=RelationshipListResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetAllCompanyLinksSerializer).validate
    def relationships(request: Request) -> Response:
        return ResolutionView().relationships_extract(params=request.params)
