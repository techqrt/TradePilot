import re

from tradepilot.constants import Constants
from tradepilot_apps.common.exceptions import ConflictError, NotFoundError
from tradepilot_apps.common.models import VerificationStatus
from tradepilot_apps.common.normalizers import normalize_email
from tradepilot_apps.companies.models import Contact

EMAIL_KEYS = ("people.email_1", "people.email_2", "people.email_3", "people.decision_maker_public_email")
PHONE_KEYS = ("people.phone_1", "people.phone_2", "people.phone_3", "people.decision_maker_public_phone")


def _digits(value) -> str:
    return re.sub(r"\D", "", value) if isinstance(value, str) else ""


class ContactVerification:
    """A contact is verified only by evidence: the company's profile must hold the contact's email or phone as a
    VERIFIED value (so the field's own source-category minimum is met), and the VERIFIED claims behind that value are
    linked to the contact. Nobody can mark a contact verified on their word alone."""

    @staticmethod
    def verify(contact_id: int) -> Contact:
        from tradepilot_apps.evidence.models import EvidenceClaim, ProfileField

        row = Contact.get(contact_id, ["company_id", "email", "phone"])
        if row is None:
            raise NotFoundError("Contact not found")
        email, phone = normalize_email(row["email"]), _digits(row["phone"])
        fields = ProfileField.objects.filter(
            company_id=row["company_id"], verification_status=VerificationStatus.VERIFIED,
            field_definition__field_key__in=EMAIL_KEYS + PHONE_KEYS,
        ).prefetch_related("selected_claims").select_related("field_definition")
        visible = set(EvidenceClaim.visible(include_restricted=False).values_list("claim_id", flat=True))
        claims = {}
        for field in fields:
            key = field.field_definition.field_key
            names_contact = (key in EMAIL_KEYS and email and normalize_email(field.value) == email) or (
                key in PHONE_KEYS and phone and _digits(field.value) == phone)
            if names_contact:
                for claim in field.selected_claims.all():
                    if claim.verification_status == VerificationStatus.VERIFIED and claim.claim_id in visible:
                        claims[claim.claim_id] = claim
        if not claims:
            raise ConflictError(Constants.contact_nothing_verified)
        return Contact.mark_verified(contact_id, list(claims.values()))
