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
from tradepilot_apps.companies.serializers.request.create.contact import CreateContactSerializer
from tradepilot_apps.companies.serializers.request.delete.contact import DeleteContactSerializer
from tradepilot_apps.companies.serializers.request.get.contact import GetAllContactsSerializer, GetContactSerializer
from tradepilot_apps.companies.serializers.request.update.contact import UpdateContactSerializer
from tradepilot_apps.companies.serializers.request.update.contact_verify import VerifyContactSerializer
from tradepilot_apps.companies.serializers.response.get.contact import ContactResponseSerializer
from tradepilot_apps.companies.serializers.response.get_all.contact import ContactListResponseSerializer
from tradepilot_apps.companies.views.contact import ContactView

CONTACT_ID = OpenApiParameter(
    name="contact_id", description="Contact id", required=True, type=OpenApiTypes.INT, location=OpenApiParameter.QUERY
)
COMPANY_FILTER = OpenApiParameter(
    name="company_id", description="Only the contacts of this company", required=False,
    type=OpenApiTypes.INT, location=OpenApiParameter.QUERY,
)


class ContactViewController:
    @staticmethod
    @extend_schema(
        summary="Create a contact",
        description="Add a contact to an active company. A contact typed in here is always user-entered and "
        "user-provided; the data origin, verification status and creator are set by the system. The email must be "
        "unused among the company's active contacts (409). Personal data: it is never written to logs.",
        request=CreateContactSerializer,
        responses=SwaggerPage.response(description="The created contact", success=201, response=ContactResponseSerializer),
    )
    @api_view(["POST"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=CreateContactSerializer).validate
    def create(request: Request) -> Response:
        return ContactView().create_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Verify a contact from evidence (MANAGER or ADMIN)",
        description="Mark a contact VERIFIED. It needs evidence: the company's profile must hold the contact's email or "
        "phone as a VERIFIED value (confirm the claim with `evidence/claim/verify/` and have enough source categories), "
        "and the VERIFIED claims behind it are linked to the contact, which also gets `lastVerifiedAt`. MANAGER or "
        "ADMIN only. 409 when no verified evidence names the contact's email or phone. Changing the contact's email or "
        "phone afterwards resets it to USER_PROVIDED. Calling it again renews the date.",
        request=VerifyContactSerializer,
        responses=SwaggerPage.response(description="The verified contact", response=ContactResponseSerializer),
    )
    @api_view(["PUT"])
    @permission_classes([IsManagerOrAdminRole])
    @SerializerValidations(serializer=VerifyContactSerializer).validate
    def verify(request: Request) -> Response:
        return ContactView().verify_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Update a contact",
        description=("Change a contact. Send only the fields that change: a field set to null is cleared, a field "
            "left out is not touched. A contact cannot move to another company, and its name cannot be cleared. Only the person who added it, the sales owner of its company, a MANAGER or an ADMIN can change it (403 otherwise)."
            " Optional `expected_updated_at` (the `updatedAt` you read, sent back unchanged): 409 and nothing saved if the record changed since."),
        request=UpdateContactSerializer,
        responses=SwaggerPage.response(description="The updated contact", response=ContactResponseSerializer),
    )
    @api_view(["PUT"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=UpdateContactSerializer).validate
    def update(request: Request) -> Response:
        return ContactView().update_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Delete a contact",
        description="Deactivate a contact (soft delete). Only the person who added it, a MANAGER or an ADMIN (403 "
        "otherwise).",
        parameters=[CONTACT_ID],
        responses=SwaggerPage.response(description="Contact deactivated", response=EnvelopeSerializer),
    )
    @api_view(["DELETE"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=DeleteContactSerializer).validate
    def delete(request: Request) -> Response:
        return ContactView().delete_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="Get one contact",
        description="Get one active contact of an active company. Use `values` to pick fields.",
        parameters=[CONTACT_ID, *SwaggerPage.get_parameters()],
        responses=SwaggerPage.response(description="The contact", response=ContactResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetContactSerializer).validate
    def get(request: Request) -> Response:
        return ContactView().get_extract(params=request.params)

    @staticmethod
    @extend_schema(
        summary="List contacts of a company",
        description="List active contacts, a page at a time, optionally of one company. `search_key` looks at the "
        "name. Sort with the response field names (contactId, fullName, jobTitle, seniority, createdAt, updatedAt); "
        "filter_key: companyId, seniority, department, buyingRole, influenceLevel, preferredChannel, dataOrigin, "
        "doNotContact. Contacts of a deactivated company are never listed (404 when company_id points at one).",
        parameters=[
            *SwaggerPage.get_all_parameters(filter_keys=[
                "companyId", "seniority", "department", "buyingRole", "influenceLevel", "preferredChannel",
                "dataOrigin", "doNotContact"]),
            COMPANY_FILTER,
        ],
        responses=SwaggerPage.response(description="A page of contacts", response=ContactListResponseSerializer),
    )
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    @SerializerValidations(serializer=GetAllContactsSerializer).validate
    def get_all(request: Request) -> Response:
        return ContactView().get_all_extract(params=request.params)
