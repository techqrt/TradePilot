from typing import Any

from django.db import transaction

from tradepilot_apps.common.exceptions import BusinessRuleError
from tradepilot_apps.common.models import SourceType, VerificationStatus
from tradepilot_apps.dictionary.models import Cardinality, FieldDefinition, OwnerType
from tradepilot_apps.evidence.models import ConflictSet, ConflictStatus, EvidenceClaim, ProfileField
from tradepilot_apps.evidence.services.comparison import comparison_key
from tradepilot_apps.evidence.services.guards import assert_writable

STATUS_RANK = {
    VerificationStatus.UNVERIFIED: 1,
    VerificationStatus.INFERRED: 2,
    VerificationStatus.USER_PROVIDED: 3,
    VerificationStatus.VERIFIED: 4,
}
# What a person says, or what we already hold internally, is not an independent outside source.
NOT_INDEPENDENT_SOURCES = (SourceType.USER_ENTRY, SourceType.INTERNAL_CRM)


def live_claims(company, field_key: str) -> list[EvidenceClaim]:
    """The claims that currently speak for a field: not superseded, and not a claim that lost a resolved conflict."""
    claims = (
        EvidenceClaim.objects.filter(company=company, field_definition__field_key=field_key, superseded_by__isnull=True)
        .select_related("conflict_set")
        .order_by("created_at", "claim_id")
    )
    return [claim for claim in claims if not _lost_a_resolved_conflict(claim)]


def _lost_a_resolved_conflict(claim: EvidenceClaim) -> bool:
    conflict = claim.conflict_set
    return conflict is not None and conflict.status == ConflictStatus.RESOLVED and conflict.selected_claim_id != claim.claim_id


class ProfileService:
    """The only writer of ProfileField. Every write creates a claim first and then rebuilds the row from claims."""

    @staticmethod
    def set_value(company, definition: FieldDefinition, value: Any, *, actor=None, **claim_fields) -> ProfileField | None:
        """A person's write (`actor`) becomes a USER_PROVIDED claim. Without an actor it is a system write: the
        caller must say where the value came from (`source_type`, `source`, ...). Ownership rules are enforced."""
        from tradepilot_apps.evidence.services.evidence_intake import EvidenceIntake

        if actor is not None:
            claim_fields = {**claim_fields, "source_type": SourceType.USER_ENTRY, "entered_by": actor}
        EvidenceIntake.add_claim(company=company, definition=definition, value=value, **claim_fields)
        return ProfileField.objects.filter(company=company, field_definition__field_key=definition.field_key).first()

    @staticmethod
    def clear_value(company, definition: FieldDefinition, actor) -> ProfileField | None:
        """A person records that a sales-owned field is now empty. History stays; the old claims are superseded."""
        from tradepilot_apps.evidence.services.evidence_intake import EvidenceIntake

        if definition.owner_type != OwnerType.SALES:
            raise BusinessRuleError("Only sales-owned fields can be cleared by a person; researched values are superseded by new evidence")
        EvidenceIntake.add_claim(
            company=company, definition=definition, value=None, allow_clear=True,
            source_type=SourceType.USER_ENTRY, entered_by=actor,
        )
        return ProfileField.objects.filter(company=company, field_definition__field_key=definition.field_key).first()

    @staticmethod
    def rebuild(company) -> int:
        """Rebuilds every profile row of a company from its claims. Returns how many fields were looked at."""
        keys = set(EvidenceClaim.objects.filter(company=company).values_list("field_definition__field_key", flat=True))
        keys |= set(ProfileField.objects.filter(company=company).values_list("field_definition__field_key", flat=True))
        for key in sorted(keys):
            definition = FieldDefinition.get_live(key)
            if definition is not None:
                ProfileService.refresh(company, definition)
        return len(keys)

    @staticmethod
    def refresh(company, definition: FieldDefinition, updated_by=None) -> ProfileField | None:
        key = definition.field_key
        claims = live_claims(company, key)
        open_conflict = ConflictSet.objects.filter(
            company=company, field_definition__field_key=key, status=ConflictStatus.OPEN
        ).first()
        existing = ProfileField.objects.filter(company=company, field_definition__field_key=key).first()
        if not claims and open_conflict is None:
            if existing is not None:
                existing.delete()  # nothing speaks for the field any more: "not researched"
            return None
        state = ProfileService._build_state(definition, claims, open_conflict)
        row = existing or ProfileField(company=company)
        row.field_definition = definition
        row.value = state["value"]
        row.verification_status = state["status"]
        row.confidence = state["confidence"]
        row.last_verified_at = state["last_verified_at"]
        row.conflict_set = state["conflict_set"]
        row.updated_by = updated_by
        with transaction.atomic():
            row.save()
            row.selected_claims.set(state["claims"])
        return row

    # ---- building the current view ----

    @staticmethod
    def _build_state(definition: FieldDefinition, claims: list[EvidenceClaim], open_conflict) -> dict:
        if open_conflict is not None:
            return ProfileService._conflicting(claims, open_conflict)
        if definition.cardinality == Cardinality.MANY:
            return ProfileService._many(definition, claims)
        groups: dict[str, list[EvidenceClaim]] = {}
        for claim in claims:
            groups.setdefault(comparison_key(claim.value), []).append(claim)
        if len(groups) > 1:  # the disagreement was accepted rather than resolved
            accepted = ConflictSet.objects.filter(
                company=claims[0].company, field_definition__field_key=definition.field_key,
                status=ConflictStatus.ACCEPTED_AS_UNRESOLVED,
            ).first()
            return ProfileService._conflicting(claims, accepted)
        return ProfileService._one(definition, claims)

    @staticmethod
    def _conflicting(claims: list[EvidenceClaim], conflict) -> dict:
        return {
            "value": None, "status": VerificationStatus.CONFLICTING, "confidence": None,
            "last_verified_at": None, "conflict_set": conflict, "claims": claims,
        }

    @staticmethod
    def _one(definition: FieldDefinition, claims: list[EvidenceClaim]) -> dict:
        best = max(claims, key=lambda c: (STATUS_RANK[c.verification_status], c.confidence if c.confidence is not None else -1, c.created_at, c.claim_id))
        status = ProfileService._cap_verified(definition, claims, best.verification_status, [c.verification_status for c in claims])
        return {
            "value": best.value, "status": status, "confidence": best.confidence,
            "last_verified_at": ProfileService._latest_verification(claims), "conflict_set": None, "claims": claims,
        }

    @staticmethod
    def _many(definition: FieldDefinition, claims: list[EvidenceClaim]) -> dict:
        elements: dict[str, Any] = {}
        for claim in claims:
            for element in claim.value if isinstance(claim.value, list) else [claim.value]:
                if element is not None:
                    elements.setdefault(comparison_key(element), element)
        statuses = [claim.verification_status for claim in claims if claim.value is not None]
        if not elements:  # a person cleared the list
            return {"value": [], "status": VerificationStatus.USER_PROVIDED, "confidence": None, "last_verified_at": None, "conflict_set": None, "claims": claims}
        weakest = min(statuses, key=lambda status: STATUS_RANK[status])
        confidences = [c.confidence for c in claims if c.confidence is not None]
        return {
            "value": list(elements.values()),
            "status": ProfileService._cap_verified(definition, claims, weakest, statuses),
            "confidence": min(confidences) if confidences else None,
            "last_verified_at": ProfileService._latest_verification(claims), "conflict_set": None, "claims": claims,
        }

    @staticmethod
    def _cap_verified(definition: FieldDefinition, claims: list[EvidenceClaim], status: str, statuses: list[str]) -> str:
        """VERIFIED needs enough independent source categories; short of that the field falls back to the best
        status it can honestly claim (UNVERIFIED if every claim is VERIFIED but too narrow)."""
        if status != VerificationStatus.VERIFIED:
            return status
        categories = {
            c.source_type for c in claims
            if c.verification_status == VerificationStatus.VERIFIED and c.source_type not in NOT_INDEPENDENT_SOURCES
        }
        if len(categories) >= definition.min_source_categories:
            return status
        others = [s for s in statuses if s != VerificationStatus.VERIFIED]
        return max(others, key=lambda s: STATUS_RANK[s]) if others else VerificationStatus.UNVERIFIED

    @staticmethod
    def _latest_verification(claims: list[EvidenceClaim]):
        dates = [c.last_verified_at for c in claims if c.last_verified_at is not None]
        return max(dates) if dates else None
