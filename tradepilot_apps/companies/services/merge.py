"""Merging a duplicate company into the one that survives. A manager or an admin chooses which record survives.

What moves: contacts, follow-ups, notes. What stays behind with the hidden record: everything that rests on evidence (claims, profile
values, research runs, scores, gaps, conflicts, suggestions, legal entity links, import history) and any note tied to evidence. The
survivor's own values are never changed. There is no undo: the old record is hidden and cannot be restored."""

from django.db import transaction
from django.db.models import Q
from django.db.models.functions import Lower
from django.utils import timezone

from tradepilot.constants import Constants
from tradepilot_apps.activity_log.signals import record_update
from tradepilot_apps.common.exceptions import BusinessRuleError, NotFoundError
from tradepilot_apps.common.models import VerificationStatus
from tradepilot_apps.companies.models import AliasType, Company, CompanyAlias, Contact
from tradepilot_apps.companies.models.company_alias import normalize_alias
from tradepilot_apps.notes_actions.models import Action, Note
from tradepilot_apps.research.models import ACTIVE_STATUSES, ResearchRun


class CompanyMerge:
    @staticmethod
    def _company(company_id: int) -> Company:
        """A deleted company is not found; one that was merged already says so."""
        company = Company.objects.filter(pk=company_id).first()
        if company is None or (not company.is_active and company.merged_into_id is None):
            raise NotFoundError("Company not found")
        if company.merged_into_id is not None:
            raise BusinessRuleError(Constants.merge_already_merged)
        return company

    @staticmethod
    def _pair(survivor_id: int, duplicate_id: int) -> tuple[Company, Company]:
        if survivor_id == duplicate_id:
            raise BusinessRuleError(Constants.merge_same_company)
        return CompanyMerge._company(survivor_id), CompanyMerge._company(duplicate_id)

    @staticmethod
    def _plan(survivor: Company, duplicate: Company) -> dict:
        """Which rows move and which stay, worked out from the data as it is now."""
        taken = {email.lower(): pk for pk, email in Contact.objects.filter(company=survivor, is_active=True, email__isnull=False)
                 .values_list("pk", "email")}
        behind = {contact.pk: contact for contact in Contact.objects.filter(company=duplicate, is_active=True, email__isnull=False)
                  if contact.email.lower() in taken}
        remap = {pk: taken[contact.email.lower()] for pk, contact in behind.items()}
        carried = [taken[c.email.lower()] for c in behind.values() if c.do_not_contact
                   and not Contact.objects.filter(pk=taken[c.email.lower()], do_not_contact=True).exists()]
        notes = list(Note.objects.filter(company=duplicate).values("pk", "parent_note_id", "about_claim_id", "is_active"))
        tied = set(Note.evidence_claims.through.objects.filter(note__company=duplicate).values_list("note_id", flat=True))
        tied |= {row["pk"] for row in notes if row["about_claim_id"] is not None}
        root = {row["pk"]: row["parent_note_id"] or row["pk"] for row in notes}
        staying_roots = {root[pk] for pk in tied}
        stays = {row["pk"] for row in notes if root[row["pk"]] in staying_roots}
        alias_value = duplicate.display_name
        known = {normalize_alias(AliasType.TRADING_NAME, alias_value)}
        known_here = {survivor.normalized_name, *CompanyAlias.objects.filter(company=survivor).values_list("normalized_value", flat=True)}
        return {
            "behind": behind, "remap": remap, "carried": carried, "stay_notes": stays,
            "moving_notes": [row for row in notes if row["pk"] not in stays],
            "adds_alias": not (known & known_here),
        }

    @staticmethod
    def _blockers(survivor: Company, duplicate: Company) -> list[str]:
        busy = ResearchRun.objects.filter(company__in=[survivor, duplicate], status__in=ACTIVE_STATUSES).exists()
        return [Constants.merge_run_active] if busy else []

    @staticmethod
    def _summary(survivor: Company, duplicate: Company, plan: dict, blockers: list[str]) -> dict:
        contacts = Contact.objects.filter(company=duplicate, is_active=True)
        return {
            "survivor_id": survivor.pk, "survivor_name": survivor.display_name,
            "duplicate_id": duplicate.pk, "duplicate_name": duplicate.display_name,
            "contacts_moving": contacts.count() - len(plan["behind"]), "contacts_staying_behind": len(plan["behind"]),
            "do_not_contact_carried": len(set(plan["carried"])),
            "notes_moving": sum(1 for row in plan["moving_notes"] if row["is_active"]),
            "notes_staying_behind": Note.objects.filter(pk__in=plan["stay_notes"], is_active=True).count(),
            "follow_ups_moving": Action.objects.filter(company=duplicate, is_active=True).count(),
            "name_becomes_alias": plan["adds_alias"], "blockers": blockers,
        }

    @staticmethod
    def preview(survivor_id: int, duplicate_id: int) -> dict:
        survivor, duplicate = CompanyMerge._pair(survivor_id, duplicate_id)
        return CompanyMerge._summary(survivor, duplicate, CompanyMerge._plan(survivor, duplicate), CompanyMerge._blockers(survivor, duplicate))

    @staticmethod
    def merge(survivor_id: int, duplicate_id: int) -> dict:
        """All or nothing. Rows are moved with bulk updates (no per-row validation), so every rule that save() checks is kept here."""
        with transaction.atomic():
            survivor, duplicate = CompanyMerge._pair(survivor_id, duplicate_id)
            blockers = CompanyMerge._blockers(survivor, duplicate)
            if blockers:
                raise BusinessRuleError(blockers[0])
            plan = CompanyMerge._plan(survivor, duplicate)
            summary = CompanyMerge._summary(survivor, duplicate, plan, blockers)
            now = timezone.now()
            for old, new in plan["remap"].items():  # the same person: their follow-ups and notes go to the survivor's contact
                Action.objects.filter(company=duplicate, contact_id=old).update(contact_id=new, updated_at=now)
                Note.objects.filter(company=duplicate, contact_id=old).exclude(pk__in=plan["stay_notes"]).update(contact_id=new, updated_at=now)
            Contact.objects.filter(pk__in=plan["carried"]).update(do_not_contact=True, updated_at=now)
            Contact.objects.filter(company=duplicate).exclude(pk__in=plan["behind"]).update(company_id=survivor.pk, updated_at=now)
            Action.objects.filter(company=duplicate).update(company_id=survivor.pk, updated_at=now)
            Note.objects.filter(company=duplicate).exclude(pk__in=plan["stay_notes"]).update(company_id=survivor.pk, updated_at=now)
            if plan["adds_alias"]:
                CompanyAlias.objects.create(company=survivor, alias_type=AliasType.TRADING_NAME, value=duplicate.display_name,
                                            verification_status=VerificationStatus.USER_PROVIDED)
            Company.mark_merged(duplicate.pk, survivor.pk)
            record_update(Company, survivor.pk, ["contacts", "actions", "notes"])  # bulk updates send no signal: the survivor gained these
        return summary
