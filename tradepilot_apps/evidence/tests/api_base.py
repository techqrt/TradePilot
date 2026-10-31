from tradepilot_apps.common.models import ComplianceStatus, SourceType, VerificationStatus
from tradepilot_apps.companies.models import Company
from tradepilot_apps.companies.tests.api_base import CompaniesApiTestCase
from tradepilot_apps.dictionary.models import Cardinality, DataType, FieldDefinition, OwnerType
from tradepilot_apps.evidence.models import EvidenceClaim
from tradepilot_apps.evidence.services.evidence_intake import EvidenceIntake
from tradepilot_apps.evidence.services.profile_service import ProfileService
from tradepilot_apps.evidence.tests.factories import NOW, make_definition, make_source

SOURCE_TYPES = [SourceType.OFFICIAL_COMPANY, SourceType.GOVERNMENT_REGISTRY, SourceType.NEWS_PRESS, SourceType.RETAILER_WEBSITE]


class EvidenceApiTestCase(CompaniesApiTestCase):
    """Signed in as SALES. Data is created through `EvidenceIntake` and `ProfileService`, the way the product does it,
    never by writing claim or profile rows directly."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.company = Company.create("Example Co", cls.admin.pk)
        cls.model_field = make_definition("company.business_model", label="Business model", min_source_categories=3)
        cls.status_field = make_definition("company.status", label="Status")
        cls.stage = make_definition("internal.opportunity_stage", label="Opportunity stage", owner_type=OwnerType.SALES,
                                    module="INTERNAL_RELATIONSHIP")
        cls.tags = make_definition("channels.marketplaces", label="Marketplaces", data_type=DataType.LIST,
                                   cardinality=Cardinality.MANY, module="SALES_CHANNELS_DISTRIBUTION")

    # ---- data, through the real services ----

    def research(self, definition: FieldDefinition, value, *, source=None, source_type: str = SourceType.OFFICIAL_COMPANY,
                 company: Company | None = None, status: str = VerificationStatus.UNVERIFIED, **fields) -> EvidenceClaim:
        """A researched claim from a source. A VERIFIED one carries what VERIFIED needs: evidence and a date."""
        source = source or make_source(source_type)
        if status == VerificationStatus.VERIFIED:
            fields = {"supporting_evidence": "quote", "last_verified_at": NOW, **fields}
        return EvidenceIntake.add_claim(
            company=company or self.company, definition=definition, value=value, source_type=source.source_type,
            source=source, verification_status=status, **fields)

    def verified_by_three_sources(self, definition: FieldDefinition, value) -> None:
        for source_type in SOURCE_TYPES[:3]:
            self.research(definition, value, source_type=source_type, status=VerificationStatus.VERIFIED)

    def conflict(self, definition: FieldDefinition | None = None, values=("Retailer", "Wholesaler")) -> list[EvidenceClaim]:
        """Two sources disagree about one field: EvidenceIntake opens a conflict set."""
        definition = definition or self.status_field
        return [self.research(definition, value, source_type=SOURCE_TYPES[index]) for index, value in enumerate(values)]

    def restricted_source(self, source_type: str = SourceType.RETAILER_WEBSITE):
        return make_source(source_type, compliance_status=ComplianceStatus.RESTRICTED)

    def person_sets(self, definition: FieldDefinition, value, actor=None, company: Company | None = None):
        return ProfileService.set_value(company or self.company, definition, value, actor=actor or self.user)
