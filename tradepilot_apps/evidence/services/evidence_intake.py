from typing import Any

from django.db import transaction

from tradepilot_apps.common.exceptions import BusinessRuleError, ForbiddenError
from tradepilot_apps.common.models import ProviderCode, SourceType, VerificationStatus
from tradepilot_apps.dictionary.models import Cardinality, FieldDefinition
from tradepilot_apps.dictionary.value_validation import validate_field_value
from tradepilot_apps.evidence.models import ConflictSet, ConflictStatus, EvidenceClaim
from tradepilot_apps.evidence.services.comparison import comparison_key
from tradepilot_apps.evidence.services.guards import assert_writable
from tradepilot_apps.evidence.services.profile_service import ProfileService, live_claims


class EvidenceIntake:
    """Where every claim enters. It never overwrites: a different value from another origin starts a conflict,
    a correction from the same origin supersedes the old claim, and the old claim stays."""

    @staticmethod
    def add_claim(
        *,
        company,
        definition: FieldDefinition,
        value: Any,
        source_type: str,
        source=None,
        intake=None,
        research_run=None,
        research_question=None,
        supporting_evidence: str = "",
        evidence_scope: str | None = None,
        confidence: int | None = None,
        last_verified_at=None,
        verification_status: str | None = None,
        is_ai_generated: bool = False,
        extracted_by: str = "",
        entered_by=None,
        supersedes: EvidenceClaim | None = None,
        allow_clear: bool = False,
    ) -> EvidenceClaim:
        human = entered_by is not None
        if human and not entered_by.is_active:
            raise ForbiddenError("Only an active user can enter a value")
        if not company.is_active:
            raise BusinessRuleError("Claims cannot be added to an inactive company")
        assert_writable(definition, human=human)
        if verification_status == VerificationStatus.CONFLICTING:
            raise BusinessRuleError("A claim is never CONFLICTING; disagreement is recorded in a conflict set")
        clean_value = None if (allow_clear and value is None) else validate_field_value(definition, value)
        with transaction.atomic():
            claim = EvidenceClaim.objects.create(
                company=company, field_definition=definition, value=clean_value, source_type=source_type, source=source,
                intake=intake, research_run=research_run, research_question=research_question,
                supporting_evidence=supporting_evidence, evidence_scope=evidence_scope, confidence=confidence,
                last_verified_at=last_verified_at, is_ai_generated=is_ai_generated, extracted_by=extracted_by,
                entered_by=entered_by, verification_status=verification_status or VerificationStatus.UNVERIFIED,
            )
            EvidenceIntake._supersede(claim, definition, supersedes)
            EvidenceIntake._group_conflicts(claim, definition)
            ProfileService.refresh(company, definition, updated_by=entered_by)
        return claim

    @staticmethod
    def _supersede(claim: EvidenceClaim, definition: FieldDefinition, explicit: EvidenceClaim | None) -> None:
        current = [c for c in EvidenceClaim.objects.filter(
            company=claim.company, field_definition__field_key=definition.field_key, superseded_by__isnull=True
        ).exclude(pk=claim.pk)]
        replaced: dict[int, EvidenceClaim] = {}
        if explicit is not None:
            if explicit.pk not in {c.pk for c in current}:
                raise BusinessRuleError("The claim to supersede must be a current claim of the same company and field")
            replaced[explicit.pk] = explicit
        for older in current:
            if EvidenceIntake._is_correction(claim, older, definition):
                replaced[older.pk] = older
        for older in replaced.values():
            older.superseded_by = claim
            older.save()

    @staticmethod
    def _is_correction(new: EvidenceClaim, older: EvidenceClaim, definition: FieldDefinition) -> bool:
        """Does the new claim replace the older one rather than compete with it?"""
        if definition.cardinality == Cardinality.MANY:
            # A list is built from many claims; only a repeat of the same element from the same source replaces one.
            return (new.source_id is not None and new.source_id == older.source_id
                    and comparison_key(new.value) == comparison_key(older.value))
        if definition.owner_type == "SALES":  # a manual state field: the latest entry is the value
            return True
        if new.source_id is not None and new.source_id == older.source_id:  # the same source, read again
            return True
        if EvidenceIntake._is_newer_reading(new, older):
            return True
        return (new.entered_by_id is not None and new.source_type == SourceType.USER_ENTRY
                and older.source_type == SourceType.USER_ENTRY and older.entered_by_id == new.entered_by_id)

    @staticmethod
    def _is_newer_reading(new: EvidenceClaim, older: EvidenceClaim) -> bool:
        """Researching a company again words the same answer differently; that is not a disagreement (owner decision 2026-12-03).
        A web search answer from a later run replaces the search answer of an earlier one, and a page of a website read again
        (its content changed) replaces what that same page said before. Anything a person entered, a VERIFIED claim, and a claim
        already in a conflict are left for the normal rules: only a person settles those."""
        if new.entered_by_id is not None or older.entered_by_id is not None or older.conflict_set_id is not None:
            return False
        if older.verification_status == VerificationStatus.VERIFIED or new.source is None or older.source is None:
            return False
        if new.source.provider != older.source.provider:
            return False
        if new.source.provider == ProviderCode.LLM_WEB_SEARCH:
            return None not in (new.research_run_id, older.research_run_id) and new.research_run_id != older.research_run_id
        return new.source.provider == ProviderCode.WEBSITE_FETCH and bool(new.source.url) and new.source.url == older.source.url

    @staticmethod
    def _group_conflicts(claim: EvidenceClaim, definition: FieldDefinition) -> None:
        if definition.cardinality != Cardinality.ONE:
            return
        claims = [c for c in live_claims(claim.company, definition.field_key) if c.value is not None]
        if len({comparison_key(c.value) for c in claims}) <= 1:
            return
        conflict = ConflictSet.objects.filter(company=claim.company, field_definition=definition, status=ConflictStatus.OPEN).first()
        if conflict is None:
            conflict = ConflictSet.objects.create(company=claim.company, field_definition=definition)
        for member in claims:
            if member.conflict_set_id != conflict.pk:
                member.conflict_set = conflict
                member.save()
