"""Erasing a named person on request. Evidence claims are otherwise never deleted; this is the one deliberate exception.

It deletes every claim that names the person (or their email or phone), rebuilds the affected profile fields, anonymises their
contact rows, and replaces mentions in every other text or JSON column of the application (notes, actions, suggestions, gaps,
sources, stored provider responses). It keeps only hashes, so research will not collect the person again.

It cannot reach: backups and copies of the database, log files, uploaded files, or what a provider holds. A name written another way
('Smith, Dana', initials) is not found. Staff accounts are not touched."""

import json
import re
from dataclasses import dataclass, field

from django.apps import apps
from django.db import models, transaction
from django.utils import timezone

from tradepilot_apps.common.exceptions import BusinessRuleError, ForbiddenError
from tradepilot_apps.common.normalizers import normalize_email, normalize_name
from tradepilot_apps.companies.models import Contact
from tradepilot_apps.evidence.models import ConflictDecision, ConflictSet, ConflictStatus, ErasedPerson, EvidenceClaim, ProfileField
from tradepilot_apps.evidence.models.erased_person import email_hash, name_hash
from tradepilot_apps.evidence.services.profile_service import ProfileService

MARK = "[erased]"
EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
SKIP_APPS = {"accounts", "dictionary", "activity_log"}
SKIP_MODELS = {"EvidenceClaim", "Contact", "ErasedPerson"}


@dataclass
class Target:
    name: str
    emails: set[str] = field(default_factory=set)
    phones: set[str] = field(default_factory=set)  # digits only, at least seven

    def mentioned_in(self, text: str) -> bool:
        if f" {normalize_name(self.name)} " in f" {normalize_name(text)} ":
            return True
        lowered = text.casefold()
        if any(email in lowered for email in self.emails):
            return True
        return any(phone in re.sub(r"\D", "", chunk) for phone in self.phones for chunk in re.findall(r"\+?[\d ()\-.]{7,}", text))

    def scrub(self, text: str) -> str:
        words = [re.escape(word) for word in self.name.split()]
        cleaned = re.sub(r"[\W_]+".join(words), MARK, text, flags=re.IGNORECASE)
        for email in self.emails:
            cleaned = re.sub(re.escape(email), MARK, cleaned, flags=re.IGNORECASE)
        return MARK if self.mentioned_in(cleaned) else cleaned  # written another way: drop the whole value rather than leave it


def _as_text(value) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False) if value is not None else ""


def _scrub_value(target: Target, value):
    if isinstance(value, str):
        return target.scrub(value) if target.mentioned_in(value) else value
    if isinstance(value, list):
        return [_scrub_value(target, item) for item in value]
    if isinstance(value, dict):
        return {key: _scrub_value(target, item) for key, item in value.items()}
    return value


def build_target(name: str, email: str = "", phone: str = "") -> Target:
    clean = " ".join((name or "").split())
    if len(normalize_name(clean).split()) < 2:
        raise BusinessRuleError("Give the person's full name (at least two words), so that nobody else is erased by accident")
    target = Target(clean)
    if email.strip():
        target.emails.add(normalize_email(email))
    digits = re.sub(r"\D", "", phone or "")
    if len(digits) >= 7:
        target.phones.add(digits)
    for contact_name, contact_email, contact_phone in Contact.objects.values_list("full_name", "email", "phone"):
        if normalize_name(contact_name) == normalize_name(clean):
            if contact_email:
                target.emails.add(normalize_email(contact_email))
            if len(re.sub(r"\D", "", contact_phone or "")) >= 7:
                target.phones.add(re.sub(r"\D", "", contact_phone))
    for value in EvidenceClaim.objects.filter(field_definition__field_key__startswith="people.").values_list("value", flat=True):
        text = _as_text(value).strip('"[]')
        if normalize_name(text).startswith(normalize_name(clean) + " "):  # a list line: 'Name, Title, email, phone'
            target.emails.update(normalize_email(found) for found in EMAIL.findall(text))
    return target


def matching_claims(target: Target) -> list[EvidenceClaim]:
    rows = EvidenceClaim.objects.select_related("company", "field_definition").iterator()
    return [claim for claim in rows if target.mentioned_in(f"{_as_text(claim.value)} \n {claim.supporting_evidence}")]


def matching_contacts(target: Target) -> list[int]:
    return [pk for pk, name, email in Contact.objects.values_list("pk", "full_name", "email")
            if normalize_name(name) == normalize_name(target.name) or (email and normalize_email(email) in target.emails)]


def _text_models():
    for model in apps.get_models():
        if not model.__module__.startswith("tradepilot_apps.") or model._meta.app_label in SKIP_APPS or model.__name__ in SKIP_MODELS:
            continue
        columns = [f.attname for f in model._meta.concrete_fields
                   if isinstance(f, (models.CharField, models.TextField, models.JSONField)) and not f.choices and not f.primary_key]
        if columns:
            yield model, columns


def matching_rows(target: Target) -> list[tuple[type, int, dict]]:
    found = []
    for model, columns in _text_models():
        for row in model.objects.values("pk", *columns).iterator():
            changes = {name: _scrub_value(target, row[name]) for name in columns if row[name] not in (None, "")}
            changes = {name: value for name, value in changes.items() if value != row[name]}
            if changes:
                found.append((model, row["pk"], changes))
    return found


def preview(target: Target) -> dict:
    rows = matching_rows(target)
    by_table: dict[str, int] = {}
    for model, _, _ in rows:
        by_table[model._meta.db_table] = by_table.get(model._meta.db_table, 0) + 1
    claims = matching_claims(target)
    return {"claims": len(claims), "companies": len({claim.company_id for claim in claims}), "contacts": len(matching_contacts(target)),
            "otherRows": by_table}


def erase(target: Target, person) -> ErasedPerson:
    """Does it, in one transaction. Only an active ADMIN."""
    from tradepilot_apps.research.models import ResearchGap
    from tradepilot_apps.notes_actions.models import Note

    if not (person and person.is_active and person.role == "ADMIN"):
        raise ForbiddenError("Only an ADMIN can erase a person")
    with transaction.atomic():
        claims = matching_claims(target)
        ids = {claim.pk for claim in claims}
        affected = {(claim.company_id, claim.field_definition.field_key): (claim.company, claim.field_definition) for claim in claims}
        conflicts = {claim.conflict_set_id for claim in claims if claim.conflict_set_id}
        ConflictSet.objects.filter(selected_claim_id__in=ids).update(
            status=ConflictStatus.ACCEPTED_AS_UNRESOLVED, selected_claim=None, updated_at=timezone.now())
        ConflictDecision.objects.filter(selected_claim_id__in=ids).update(selected_claim=None)
        Note.objects.filter(about_claim_id__in=ids).update(about_claim=None)
        ResearchGap.objects.filter(resolved_by_claim_id__in=ids).update(resolved_by_claim=None)
        successors = {claim.pk: claim.superseded_by_id for claim in claims}
        for older in EvidenceClaim.objects.filter(superseded_by_id__in=ids).exclude(pk__in=ids):
            next_id = older.superseded_by_id
            while next_id in successors:
                next_id = successors[next_id]
            EvidenceClaim.objects.filter(pk=older.pk).update(superseded_by_id=next_id)
        EvidenceClaim.objects.filter(pk__in=ids).update(superseded_by=None, conflict_set=None)
        EvidenceClaim.objects.filter(pk__in=ids).delete()  # the queryset delete: claims refuse to delete one at a time
        for conflict in ConflictSet.objects.filter(pk__in=conflicts, claims__isnull=True):
            ProfileField.objects.filter(conflict_set=conflict).update(conflict_set=None)
            ConflictDecision.objects.filter(conflict=conflict).delete()
            conflict.delete()
        for pk in matching_contacts(target):
            Contact.objects.filter(pk=pk).update(full_name="Erased person", email=None, phone=None, linkedin_url=None, job_title=None,
                                                 external_ref=None, do_not_contact=True, is_active=False, updated_at=timezone.now())
        rows = matching_rows(target)
        for model, pk, changes in rows:
            model.objects.filter(pk=pk).update(**changes)
        for company, definition in affected.values():
            ProfileService.refresh(company, definition)
        record = ErasedPerson.objects.create(name_hash=name_hash(target.name), erased_by=person, claims_removed=len(ids), rows_scrubbed=len(rows))
        for email in target.emails:
            ErasedPerson.objects.create(name_hash=name_hash(target.name), email_hash=email_hash(email), erased_by=person)
    return record
