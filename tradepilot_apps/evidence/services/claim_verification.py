from django.db import transaction
from django.utils import timezone

from tradepilot.constants import Constants
from tradepilot_apps.accounts.models import User
from tradepilot_apps.common.exceptions import BusinessRuleError, ConflictError, NotFoundError
from tradepilot_apps.common.models import VerificationStatus
from tradepilot_apps.dictionary.models import FieldDefinition
from tradepilot_apps.evidence.models import ErasedPerson, EvidenceClaim
from tradepilot_apps.evidence.services.evidence_intake import EvidenceIntake


class ClaimVerification:
    """A manager confirms a researched claim against the source it already cites.

    The confirmation is a new claim: the same value, source category, source and quoted line, marked VERIFIED, with the
    confirmer and the time. It replaces the old one (which is kept). Because it keeps the source category of the
    original, a field that needs two categories still needs a second one: a person cannot add a category by confirming.
    """

    @staticmethod
    def verify(claim_id: int, person: User, note: str) -> EvidenceClaim:
        with transaction.atomic():
            original = EvidenceClaim.visible(include_restricted=False).filter(claim_id=claim_id).select_related("source").first()
            if original is None:
                raise NotFoundError("Claim not found")
            if original.superseded_by_id is not None:
                raise ConflictError(Constants.claim_not_current)
            if original.conflict_set_id is not None:
                raise ConflictError(Constants.claim_in_conflict)
            if original.verification_status == VerificationStatus.VERIFIED:
                raise ConflictError(Constants.claim_already_verified)
            if original.source_id is None or original.value is None or not original.supporting_evidence.strip():
                raise BusinessRuleError(Constants.claim_cannot_be_checked)
            definition = FieldDefinition.get_live(original.field_definition.field_key)
            if definition is None or not definition.allow_user_entry:
                raise BusinessRuleError(Constants.claim_field_no_entry)
            if ErasedPerson.blocks_value(original.value) or ErasedPerson.blocks_value(note.split()):
                raise BusinessRuleError(Constants.import_value_erased)
            return EvidenceIntake.add_claim(
                company=original.company, definition=definition, value=original.value, source_type=original.source_type,
                source=original.source, intake=original.intake, research_run=original.research_run,
                research_question=original.research_question,
                supporting_evidence=f"{original.supporting_evidence.strip()}\n\nChecked by a person: {note.strip()}",
                evidence_scope=original.evidence_scope, confidence=original.confidence, last_verified_at=timezone.now(),
                verification_status=VerificationStatus.VERIFIED, entered_by=person, supersedes=original,
            )
