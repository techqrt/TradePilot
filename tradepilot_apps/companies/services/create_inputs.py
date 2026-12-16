"""The optional details a person gives while adding a company (handover section 2). They are stored before research starts:
a brand name becomes an alias (research names it in its searches), a contact becomes a Contact, notes become a Note, and the
input is kept as given in an IntakeRecord. Notes and contacts are never sent to a model."""

import json
import re

from tradepilot_apps.common.models import VerificationStatus
from tradepilot_apps.common.normalizers import is_valid_domain, normalize_domain, normalize_name
from tradepilot_apps.companies.dataclasses.request.create.company import CreateCompany
from tradepilot_apps.companies.models import AliasType, Company, CompanyAlias, Contact
from tradepilot_apps.intake.models import ExtractionStatus, InputType, IntakeRecord
from tradepilot_apps.notes_actions.models import Note, NoteType
from tradepilot_apps.research.agents.identity import domain_matches_name, name_core

EMAIL_OR_LINK = re.compile(r"(?:@|https?://|\bwww\.)([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)", re.IGNORECASE)
NOTE_TYPES = {InputType.EMAIL_THREAD: NoteType.EMAIL, InputType.WHATSAPP_THREAD: NoteType.WHATSAPP,
              InputType.MEETING_NOTES: NoteType.MEETING}


def website_from_inputs(params: CreateCompany) -> str | None:
    """A domain from the contact email or an address in the notes, kept only when it matches the company or brand name, so a
    free-mail or third-party address is never taken as the company's website."""
    found = []
    if params.contact_email:
        found.append(params.contact_email.rsplit("@", 1)[-1])
    found += EMAIL_OR_LINK.findall(params.notes_text or "")
    cores = [name_core(name) for name in (params.display_name, params.brand_name) if name]
    for value in found:
        domain = normalize_domain(value)
        if is_valid_domain(domain) and any(domain_matches_name(domain, core) for core in cores):
            return domain
    return None


def save_create_inputs(company: Company, params: CreateCompany) -> None:
    """Call inside the transaction that creates the company. Does nothing when no optional detail was sent."""
    given = params.inputs
    if not given:
        return
    if params.brand_name and normalize_name(params.brand_name) != normalize_name(company.display_name):
        CompanyAlias.objects.create(company=company, alias_type=AliasType.BRAND, value=params.brand_name,
                                    verification_status=VerificationStatus.USER_PROVIDED)
    if params.contact_name:
        contact = {"email": params.contact_email, "phone": params.contact_phone}
        Contact.create(company.pk, params.contact_name, params.user_id, **{key: value for key, value in contact.items() if value})
    if params.notes_text:
        Note.create(company.pk, params.notes_text, params.user_id, NOTE_TYPES.get(params.notes_type, NoteType.GENERAL))
    kind = (params.notes_type or InputType.SALES_NOTES) if params.notes_text else (
        InputType.CONTACT_PERSON if params.contact_name else InputType.EMAIL_ADDRESS if params.contact_email
        else InputType.BRAND_NAME if params.brand_name else InputType.COMPANY_NAME)
    IntakeRecord.objects.create(company=company, input_type=kind, raw_text=json.dumps(given, ensure_ascii=False),
                                extraction_status=ExtractionStatus.DONE, research_objective=params.research_objective,
                                submitted_by_id=params.user_id)
