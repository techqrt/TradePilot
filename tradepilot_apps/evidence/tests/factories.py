"""Builders for tests. All values are obviously synthetic."""
from datetime import datetime, timezone

from tradepilot_apps.common.models import SourceType, VerificationStatus
from tradepilot_apps.dictionary.models import Cardinality, DataType, FieldDefinition, OwnerType
from tradepilot_apps.evidence.models import EvidenceClaim, Source

NOW = datetime(2026, 6, 1, 12, tzinfo=timezone.utc)


def make_definition(key: str = "company.business_model", **overrides) -> FieldDefinition:
    values = {
        "label": key, "module": "COMPANY_PROFILE", "data_type": DataType.TEXT, "cardinality": Cardinality.ONE,
        "owner_type": OwnerType.RESEARCH, "allow_user_entry": True, **overrides,
    }
    return FieldDefinition.objects.create(field_key=key, **values)


def make_source(source_type: str = SourceType.OFFICIAL_COMPANY, **overrides) -> Source:
    values = {"title": f"Example {source_type}", "url": f"https://example.com/{source_type.lower()}", **overrides}
    return Source.objects.create(source_type=source_type, **values)


def make_claim(company, definition, value="x", *, status=VerificationStatus.UNVERIFIED, source_type=SourceType.OFFICIAL_COMPANY,
               source=None, scope=None, confidence=None, **overrides) -> EvidenceClaim:
    """Creates a claim directly (no intake rules), which is what the model-level tests need."""
    proof = {}
    if status == VerificationStatus.VERIFIED:
        source = source or make_source(source_type)
        proof = {"supporting_evidence": "quote", "last_verified_at": NOW}
    return EvidenceClaim.objects.create(
        company=company, field_definition=definition, value=value, source_type=source_type, source=source,
        verification_status=status, evidence_scope=scope, confidence=confidence, **proof, **overrides,
    )


def make_verified_claim(company, definition=None, scope=None, source_type=SourceType.OFFICIAL_COMPANY) -> EvidenceClaim:
    definition = definition or FieldDefinition.get_live("company.status") or make_definition("company.status")
    return make_claim(company, definition, "ok", status=VerificationStatus.VERIFIED, scope=scope, source_type=source_type)


def link(instance, *claims) -> None:
    """Links evidence claims to an evidence-backed row (note, contact, relationship ...)."""
    instance.evidence_claims.add(*claims)
