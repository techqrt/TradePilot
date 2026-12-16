from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from tradepilot_apps.accounts.permissions import IsManagerOrAdminRole
from tradepilot_apps.common.serializer_validations import SerializerValidations
from tradepilot_apps.common.swagger import SwaggerPage
from tradepilot_apps.companies.models import EntityKind
from tradepilot_apps.companies.serializers.request.create.company import CreateCompanySerializer
from tradepilot_apps.companies.serializers.request.delete.company import DeleteCompanySerializer
from tradepilot_apps.companies.serializers.request.get.company import GetAllCompaniesSerializer, GetCompanySerializer
from tradepilot_apps.companies.serializers.request.update.company import UpdateCompanySerializer
from tradepilot_apps.companies.serializers.request.update.company_restore import RestoreCompanySerializer
from tradepilot_apps.companies.serializers.response.get.company import CompanyResponseSerializer
from tradepilot_apps.companies.serializers.response.get.company_deleted import CompanyDeletedResponseSerializer
from tradepilot_apps.companies.serializers.response.get_all.company import CompanyListResponseSerializer
from tradepilot_apps.companies.views.company import CompanyView

COMPANY_ID = OpenApiParameter(
    name="company_id", description="Company id", required=True, type=OpenApiTypes.INT, location=OpenApiParameter.QUERY
)
LIST_FILTERS = [
    OpenApiParameter(name="entity_kind", description="Only companies of this kind", required=False,
                     type=OpenApiTypes.STR, location=OpenApiParameter.QUERY, enum=[kind.value for kind in EntityKind]),
    OpenApiParameter(name="country_code", description="Only companies in this country (two letters)", required=False,
                     type=OpenApiTypes.STR, location=OpenApiParameter.QUERY),
    OpenApiParameter(name="owner_id", description="Only companies owned by this user id", required=False,
                     type=OpenApiTypes.INT, location=OpenApiParameter.QUERY),
]


class CompanyViewController:
    @staticmethod
    @extend_schema(
        summary="Create a company",
        description="Create a company (the master record; a prospect is a company in the funnel). Only the display "
        "name is required. The identity confidence, the merge target and the creator are set by the system, never by "
        "this request. The owner, when given, must be an active user. Optional details are saved before research starts: "
        "`brand_name` (kept as a brand alias; research searches with it), `contact_name` with `contact_email` and `contact_phone` (a contact), "
        "`notes_text` with `notes_type` (a note), `research_objective` (recorded only) and `criteria_id` (which research steps run; 404 if "
        "unknown). Without a `primary_domain`, a domain in the contact email or the notes is used when it matches the company or brand name. "
        "Notes and contacts are never sent to a model.",
        request=CreateCompanySerializer,
        responses=SwaggerPage.response(description="The created company", success=201, response=CompanyResponseSerializer),
    )
    @api_view(["POST"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=CreateCompanySerializer).validate
    def create(request: Request) -> Response:
        return CompanyView().create_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Update a company",
        description=("Change a company. Send only the fields that change: a field set to null is cleared, a field left "
            "out is not touched. The display name cannot be cleared. Only the person who created the company, its sales owner, a MANAGER or an ADMIN can change it (403 otherwise)."
            " Optional `expected_updated_at` (the `updatedAt` you read, sent back unchanged): 409 and nothing saved if the record changed since."),
        request=UpdateCompanySerializer,
        responses=SwaggerPage.response(description="The updated company", response=CompanyResponseSerializer),
    )
    @api_view(["PUT"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=UpdateCompanySerializer).validate
    def update(request: Request) -> Response:
        return CompanyView().update_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Delete a company (MANAGER or ADMIN)",
        description="Deactivate a company (soft delete; its notes, actions, contacts and evidence are kept). "
        "MANAGER or ADMIN only. A deactivated company and its contacts disappear from every read; the answer counts the "
        "contacts (and do-not-contact people) and follow-ups hidden with it. `company/restore` brings it back.",
        parameters=[COMPANY_ID],
        responses=SwaggerPage.response(description="Company deactivated", response=CompanyDeletedResponseSerializer),
    )
    @api_view(["DELETE"])
    @permission_classes([IsManagerOrAdminRole])
    @SerializerValidations(serializer=DeleteCompanySerializer).validate
    def delete(request: Request) -> Response:
        return CompanyView().delete_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Restore a deleted company (MANAGER or ADMIN)",
        description="Bring a deleted company back with its contacts, follow-ups, notes and evidence. MANAGER or ADMIN only. "
        "404 for an unknown id, 409 when the company is not deleted or was merged into another.",
        request=RestoreCompanySerializer,
        responses=SwaggerPage.response(description="The restored company", response=CompanyResponseSerializer),
    )
    @api_view(["PUT"])
    @permission_classes([IsManagerOrAdminRole])
    @SerializerValidations(serializer=RestoreCompanySerializer).validate
    def restore(request: Request) -> Response:
        return CompanyView().restore_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Get one company",
        description="Get one active company. Use `values` to pick fields.",
        parameters=[COMPANY_ID, *SwaggerPage.get_parameters()],
        responses=SwaggerPage.response(description="The company", response=CompanyResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetCompanySerializer).validate
    def get(request: Request) -> Response:
        return CompanyView().get_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="List companies",
        description="List active companies, a page at a time. `search_key` looks at the name, the domain and the "
        "aliases. Sort and filter with the response field names (sort_by: companyId, displayName, entityKind, "
        "primaryDomain, countryCode, ownerId, createdAt, updatedAt; filter_key: entityKind, countryCode, ownerId). "
        "Deactivated companies are never listed.",
        parameters=[*SwaggerPage.get_all_parameters(filter_keys=["entityKind", "countryCode", "ownerId"]), *LIST_FILTERS],
        responses=SwaggerPage.response(description="A page of companies", response=CompanyListResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetAllCompaniesSerializer).validate
    def get_all(request: Request) -> Response:
        return CompanyView().get_all_extract(params=request.params)
