"""S8 gate: database rules that no other test reached.

Found by switching each constraint off in a test database, one at a time, and running the whole suite: these
were the constraints for which every test still passed. Each test below fails when its constraint is removed.
"""
from django.db import IntegrityError, transaction
from django.utils import timezone

from tradepilot_apps.common.models import EvidenceBackedModel, SourceType
from tradepilot_apps.companies.models import (
    AliasType,
    CompanyAlias,
    CompanyLegalEntity,
    CompanyRelationship,
    Contact,
    LegalEntity,
    LegalEntityRelationship,
    LegalRelationshipType,
    LinkType,
    RelationshipType,
)
from tradepilot_apps.dictionary.models import FieldDefinition
from tradepilot_apps.events.models import BusinessEvent
from tradepilot_apps.evidence.models import EvidenceClaim
from tradepilot_apps.evidence.tests.base import EvidenceTestCase
from tradepilot_apps.evidence.tests.factories import make_definition
from tradepilot_apps.notes_actions.models import ActionSuggestion, Note
from tradepilot_apps.scoring.models import ProductOpportunity


def concrete_evidence_backed_models() -> set:
    found, pending = set(), list(EvidenceBackedModel.__subclasses__())
    while pending:
        model = pending.pop()
        pending.extend(model.__subclasses__())
        if not model._meta.abstract:
            found.add(model)
    return found


class ConfidenceRangeTests(EvidenceTestCase):
    """`confidence` is 0 to 100 on every evidence-backed table (the check comes from `EvidenceBackedModel`)."""

    def builders(self) -> dict:
        other = self.company.__class__.create("Other Co", self.admin.pk)
        child, parent = (LegalEntity.objects.create(legal_name=name, jurisdiction="GB") for name in ("Child", "Parent"))
        return {
            CompanyAlias: lambda: CompanyAlias.objects.create(company=self.company, alias_type=AliasType.BRAND, value="Acme"),
            LegalEntity: lambda: LegalEntity.objects.create(legal_name="Example Holdings Ltd", jurisdiction="GB"),
            CompanyLegalEntity: lambda: CompanyLegalEntity.objects.create(
                company=self.company, legal_entity=child, link_type=LinkType.CANDIDATE),
            LegalEntityRelationship: lambda: LegalEntityRelationship.objects.create(
                child=child, parent=parent, relationship_type=LegalRelationshipType.DIRECT_PARENT),
            CompanyRelationship: lambda: CompanyRelationship.objects.create(
                company=self.company, related_company=other, relationship_type=RelationshipType.RETAIL_PARTNER),
            Contact: lambda: Contact.create(self.company.pk, "Pat Example", self.admin.pk),
            BusinessEvent: lambda: BusinessEvent.objects.create(company=self.company, event_type="NEW_STORES", title="Opens 12 stores"),
            Note: lambda: Note.create(company_id=self.company.pk, content="Asked for a catalogue", created_by_id=self.sales.pk),
            ActionSuggestion: lambda: ActionSuggestion.objects.create(
                company=self.company, suggestion_type="NEXT_ACTION", title="Call the buyer", rationale="They asked for pricing",
                generated_by="test-generator", dedupe_key="gate-1"),
            ProductOpportunity: lambda: ProductOpportunity.objects.create(
                company=self.company, opportunity_kind="TOP_OPPORTUNITY", rank=1, title="Cotton throws",
                rationale="Sells home textiles", generated_by="test-generator"),
        }

    def test_every_evidence_backed_table_is_covered_here(self) -> None:
        self.assertEqual(set(self.builders()), concrete_evidence_backed_models())

    def test_confidence_must_stay_between_0_and_100(self) -> None:
        for model, build in self.builders().items():
            row = build()
            for good in (0, 100, None):
                with self.subTest(model=model.__name__, value=good):
                    model.objects.filter(pk=row.pk).update(confidence=good)
            for bad in (101, 255, -1):
                with self.subTest(model=model.__name__, value=bad), self.assertRaises(IntegrityError), transaction.atomic():
                    model.objects.filter(pk=row.pk).update(confidence=bad)


class OneApprovedVersionTests(EvidenceTestCase):
    def approve_in_place(self, definition: FieldDefinition) -> None:
        FieldDefinition.objects.filter(pk=definition.pk).update(
            dictionary_status="APPROVED", approved_by=self.admin, approved_at=timezone.now())

    def two_versions(self) -> tuple:
        """Version 1 approved, version 2 a draft beside it (a key may have one draft and one approved row)."""
        first = make_definition("company.gate_field")
        self.approve_in_place(first)
        return first, make_definition("company.gate_field", version=2)

    def test_a_field_key_has_at_most_one_approved_version(self) -> None:
        _, second = self.two_versions()
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.approve_in_place(second)

    def test_the_next_version_can_be_approved_once_the_old_one_is_deprecated(self) -> None:
        first, second = self.two_versions()
        FieldDefinition.objects.filter(pk=first.pk).update(dictionary_status="DEPRECATED")
        self.approve_in_place(second)
        self.assertEqual(FieldDefinition.objects.filter(field_key="company.gate_field", dictionary_status="APPROVED").count(), 1)


class EmptyClaimTests(EvidenceTestCase):
    """A claim without a value is only valid as a person clearing a field."""

    def create(self, **fields) -> EvidenceClaim:
        values = {"company": self.company, "field_definition": self.status_field, "value": None,
                  "source_type": SourceType.OFFICIAL_COMPANY, "verification_status": "UNVERIFIED", **fields}
        return EvidenceClaim.objects.create(**values)

    def test_only_a_person_can_record_an_empty_value(self) -> None:
        self.create(source_type=SourceType.USER_ENTRY, entered_by=self.sales, verification_status="USER_PROVIDED")
        for source_type in (SourceType.OFFICIAL_COMPANY, SourceType.GOVERNMENT_REGISTRY):
            with self.subTest(source_type=source_type), self.assertRaises(IntegrityError), transaction.atomic():
                self.create(source_type=source_type)
