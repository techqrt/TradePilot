import logging
from dataclasses import dataclass

from django.db import IntegrityError, transaction

from tradepilot.config import configurations
from tradepilot_apps.common.exceptions import BusinessRuleError, ValidationErrors
from tradepilot_apps.common.models import Priority, VerificationStatus
from tradepilot_apps.companies.models import Company, Contact
from tradepilot_apps.evidence.models import EvidenceClaim
from tradepilot_apps.notes_actions.models.action_suggestion import ActionSuggestion, SuggestionState, SuggestionType
from tradepilot_apps.notes_actions.services.suggestion_source import SuggestionDraft, SuggestionSource

logger = logging.getLogger(__name__)

IDENTITY_FIRST = "Resolve identity first"


@dataclass(frozen=True)
class StoredSuggestion:
    suggestion: ActionSuggestion
    created: bool  # False when the same dedupe key was already stored
    held_back: bool  # True when the draft was stored as a research gap instead of a recommendation


class SuggestionIntake:
    """The only code that creates suggestions, and it writes only `ActionSuggestion` (and its links to claims). It never
    creates or changes an action, a note, a claim or a company: a suggestion becomes an action only when a person accepts it.

    Rules, in order: the same `(company, dedupe_key)` is stored once; a company whose identity is not confirmed to the
    threshold gets a research gap instead of a recommendation (unless the caller gives an `override_reason`, which is
    kept); a recommendation that cannot cite evidence is a research gap too. Everything stored is INFERRED."""

    @staticmethod
    def run(source: SuggestionSource, company_id: int) -> list[StoredSuggestion]:
        stored = []
        for draft in source.suggest(company_id):
            if draft.company_id != company_id:
                raise BusinessRuleError("A source may only suggest for the company it was asked about")
            stored.append(SuggestionIntake.store(draft, default_generated_by=source.name))
        return stored

    @staticmethod
    def store(draft: SuggestionDraft, default_generated_by: str = "") -> StoredSuggestion:
        company = Company.get_active(draft.company_id)
        SuggestionIntake._check_shape(draft, default_generated_by)
        existing = ActionSuggestion.objects.filter(company_id=company.pk, dedupe_key=draft.dedupe_key).first()
        if existing is not None:
            return StoredSuggestion(existing, created=False, held_back=existing.suggestion_type == SuggestionType.RESEARCH_GAP)
        claims = SuggestionIntake._usable_claims(company, draft)
        SuggestionIntake._check_contact(company, draft)
        fields = SuggestionIntake._apply_rules(company, draft, claims)
        try:
            with transaction.atomic():
                suggestion = ActionSuggestion.objects.create(
                    company=company, contact_id=draft.contact_id, dedupe_key=draft.dedupe_key,
                    generated_by=draft.generated_by or default_generated_by, research_run_id=draft.research_run_id,
                    confidence=draft.confidence, priority_hint=draft.priority_hint, suggested_window=draft.suggested_window,
                    verification_status=VerificationStatus.INFERRED, **fields,
                )
                suggestion.evidence_claims.set(claims)
        except IntegrityError:  # another process stored the same key a moment earlier
            existing = ActionSuggestion.objects.filter(company_id=company.pk, dedupe_key=draft.dedupe_key).first()
            if existing is None:
                raise
            return StoredSuggestion(existing, created=False, held_back=existing.suggestion_type == SuggestionType.RESEARCH_GAP)
        held_back = fields["suggestion_type"] == SuggestionType.RESEARCH_GAP and draft.suggestion_type != SuggestionType.RESEARCH_GAP
        logger.info(
            "Suggestion stored: suggestion_id=%s company_id=%s type=%s held_back=%s generated_by=%s",
            suggestion.suggestion_id, company.pk, suggestion.suggestion_type, held_back, suggestion.generated_by,
        )
        return StoredSuggestion(suggestion, created=True, held_back=held_back)

    # ---- rules ----

    @staticmethod
    def _apply_rules(company: Company, draft: SuggestionDraft, claims: list[EvidenceClaim]) -> dict:
        """The stored columns: the draft as proposed, or a research gap when it cannot stand."""
        fields = {
            "suggestion_type": draft.suggestion_type, "title": draft.title.strip(), "body": draft.body.strip(),
            "rationale": draft.rationale.strip(), "missing_information": draft.missing_information.strip(),
            "override_reason": None,
        }
        if draft.suggestion_type == SuggestionType.RESEARCH_GAP:
            return fields
        held = []
        identity_unconfirmed = False
        identity = company.identity_confidence
        needed = configurations.identity_confidence_threshold
        if identity is None or identity < needed:
            if (draft.override_reason or "").strip():
                fields["override_reason"] = draft.override_reason.strip()  # kept on purpose, with the original type
            else:
                identity_unconfirmed = True
                shown = "not confirmed" if identity is None else f"{identity}"
                held.append(f"{IDENTITY_FIRST}: identity confidence is {shown}; at least {needed} is needed")
        if not claims:
            held.append("No evidence is cited for this recommendation yet")
        if held:
            prefix = IDENTITY_FIRST if identity_unconfirmed else "Needs evidence"
            fields.update(
                suggestion_type=SuggestionType.RESEARCH_GAP, title=f"{prefix}: {draft.title.strip()}"[:255],
                body="", missing_information="; ".join(held),
            )
        return fields

    @staticmethod
    def _check_shape(draft: SuggestionDraft, default_generated_by: str) -> None:
        problems = []
        if draft.suggestion_type not in SuggestionType.values:
            problems.append({"suggestion_type": [f"Allowed values: {', '.join(SuggestionType.values)}"]})
        for name in ("title", "rationale", "dedupe_key"):
            if not (getattr(draft, name) or "").strip():
                problems.append({name: ["This field is required"]})
        if not (draft.generated_by or default_generated_by or "").strip():
            problems.append({"generated_by": ["Say who generated the suggestion"]})
        if draft.confidence is not None and not 0 <= draft.confidence <= 100:
            problems.append({"confidence": ["Must be between 0 and 100"]})
        if draft.priority_hint is not None and draft.priority_hint not in Priority.values:
            problems.append({"priority_hint": [f"Allowed values: {', '.join(Priority.values)}"]})
        if draft.suggestion_type == SuggestionType.RESEARCH_GAP and not (draft.missing_information or "").strip():
            problems.append({"missing_information": ["A research gap says what is missing"]})
        if problems:
            raise ValidationErrors(problems)

    @staticmethod
    def _usable_claims(company: Company, draft: SuggestionDraft) -> list[EvidenceClaim]:
        """Only claims of this company that are not RESTRICTED can back a recommendation."""
        wanted = list(dict.fromkeys(draft.evidence_claim_ids))
        claims = list(EvidenceClaim.visible(include_restricted=False).filter(pk__in=wanted, company_id=company.pk))
        if len(claims) != len(wanted):
            raise ValidationErrors([{"evidence_claim_ids": ["Every cited claim must belong to the company and be available"]}])
        return claims

    @staticmethod
    def _check_contact(company: Company, draft: SuggestionDraft) -> None:
        if draft.contact_id is None:
            return
        contact = Contact.get(draft.contact_id, ["company_id"])
        if contact is None:
            raise ValidationErrors([{"contact_id": ["No active contact has this id"]}])
        if contact["company_id"] != company.pk:
            raise BusinessRuleError("The contact must belong to the same company as the suggestion")
