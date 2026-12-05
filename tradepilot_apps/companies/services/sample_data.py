"""Made-up records for developing screens against: the examples typed into the frontend pages (item 10 of the frontend
request), with `.example` domains and emails. They live only in a separate `sample.sqlite3`, which is removed by deleting
the file. Everything goes through the same model methods and services as real data, so the rules apply to it too; no
research is started and nothing leaves the machine. The scoring config made here is a SAMPLE, not a business decision."""

from datetime import timedelta
from pathlib import Path

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from tradepilot_apps.common.models import Channel, ComplianceStatus, Priority, ScoreDimension, SourceType, VerificationStatus
from tradepilot_apps.companies.models import Company, Contact
from tradepilot_apps.dictionary.loading import load_rows, read_rows
from tradepilot_apps.dictionary.models import FieldDefinition
from tradepilot_apps.evidence.models import EvidenceClaim, Source
from tradepilot_apps.evidence.services.evidence_intake import EvidenceIntake
from tradepilot_apps.evidence.services.profile_service import ProfileService
from tradepilot_apps.notes_actions.models import Action, ActionStatus, ActionType, Note, NoteType
from tradepilot_apps.notes_actions.models.action import ActionOutcome
from tradepilot_apps.notes_actions.models.action_suggestion import SuggestionType
from tradepilot_apps.notes_actions.services.suggestion_intake import SuggestionIntake
from tradepilot_apps.notes_actions.services.suggestion_source import SuggestionDraft
from tradepilot_apps.research.models import GapReason, ResearchGap
from tradepilot_apps.scoring.models import ScoringConfig
from tradepilot_apps.scoring.services.scoring_engine import ScoringEngine
from tradepilot_apps.tanshu.models import TanshuCapability

DICTIONARY = Path(__file__).resolve().parents[2] / "dictionary" / "data" / "field_dictionary_draft.csv"
ADMIN, MANAGER, SALES = "admin@tradepilot.example", "manager@tradepilot.example", "sales@tradepilot.example"
GENERATED_BY = "sample-data"
FORMULA = "SAMPLE ONLY, not a business decision: weighted average of the dimensions that have a value."

# name, country, category, domain, stage, value (USD), probability, days until the expected order, score
COMPANIES = [
    ("Westfield Home", "US", "Furniture", "westfieldhome.example", "Contacted", "240000", 30, 90, 94),
    ("Nikko Living GmbH", "DE", "Furniture retail", "nikkoliving.example", "Qualified", "180000", 50, 60, 91),
    ("Nordic Nest AB", "SE", "Home D\u00e9cor", "nordicnest.example", "Quotation", "125000", 60, 45, 92),
    ("Maison Moderne", "FR", "Homeware", "maisonmoderne.example", "Research", "80000", 10, 150, 87),
    ("Alpine Living", "AT", "Furniture", "alpineliving.example", "Research", "52000", None, None, 55),
    ("Urban Habitat", "GB", "Furniture", "urbanhabitat.example", "Won", "96000", 100, 15, 25),
    ("Haven & Ash", "GB", "Lifestyle", "havenash.example", None, None, None, None, 89),
    ("Raum & Form GmbH", "DE", "Home & interiors", "raumform.example", None, None, None, None, 89),
    ("NordHaus Living", "DE", "Furniture importer", "nordhaus.example", None, None, None, None, 86),
    ("Wohnform Handels GmbH", "DE", "Home & living retailer", "wohnform.example", None, None, None, None, 88),
    ("Northstar Retail", "CA", "Retail sourcing", "northstar.example", None, None, None, None, None),
    ("Parklife Design", "AU", "Decorative fabric", "parklife.example", None, None, None, None, None),
]
THIN = "Northstar Retail"  # scored by the system with too little data; "Parklife Design" is never scored


class SampleData:
    @staticmethod
    def seed(passwords: dict[str, str]) -> dict[str, int]:
        """Fills an empty database, all or nothing, and returns how much was made. `passwords` is {email: password}."""
        with transaction.atomic():
            load_rows(read_rows(DICTIONARY))  # as DRAFT: nothing is approved
            users = SampleData._users(passwords)
            SampleData._scoring_config(users[ADMIN])
            companies = SampleData._companies(users)
            SampleData._scores(companies, users[SALES])
            contact = SampleData._contacts(companies, users)
            SampleData._evidence(companies)
            SampleData._work(companies, users, contact)
            SampleData._suggestions(companies, contact)
            SampleData._capabilities(users[MANAGER])
        return {"users": len(users), "companies": len(companies)}

    @staticmethod
    def _users(passwords: dict[str, str]) -> dict:
        manager = get_user_model().objects
        return {
            ADMIN: manager.create_superuser(ADMIN, passwords[ADMIN], name="Sample Admin"),
            MANAGER: manager.create_user(MANAGER, passwords[MANAGER], name="Sample Manager", role="MANAGER"),
            SALES: manager.create_user(SALES, passwords[SALES], name="Sample Sales", role="SALES"),
        }

    @staticmethod
    def _scoring_config(admin) -> None:
        weights = {dimension: 9 for dimension in ScoreDimension.values}
        weights[ScoreDimension.values[0]] = 10
        draft = ScoringConfig.objects.create(
            version=1, weights=weights, formula_description=FORMULA, priority_thresholds={"HIGH": 70, "MEDIUM": 40},
            minimum_data_rules={"minimum_known_dimensions": 6},
        )
        ScoringConfig.activate(draft.pk, admin)

    @staticmethod
    def _field(key: str) -> FieldDefinition:
        return FieldDefinition.get_live(key)

    @staticmethod
    def _claim(company, key: str, value, source_type: str = SourceType.OFFICIAL_COMPANY, page: str = "about", **fields):
        source = Source.objects.create(
            source_type=source_type, title=f"Sample page: {company.display_name}",
            url=f"https://{company.primary_domain}/{page}", compliance_status=fields.pop("compliance", ComplianceStatus.PUBLIC_SOURCE),
        )
        return EvidenceIntake.add_claim(
            company=company, definition=SampleData._field(key), value=value, source_type=source_type, source=source,
            supporting_evidence="Made-up sample evidence", **fields,
        )

    @staticmethod
    def _companies(users: dict) -> dict[str, Company]:
        today = timezone.now().date()
        companies = {}
        for index, (name, country, category, domain, stage, value, chance, days, _) in enumerate(COMPANIES):
            owner = users[SALES] if index % 2 == 0 else users[MANAGER]
            company = Company.create(name, users[SALES].pk, country_code=country, primary_domain=domain, owner_id=owner.pk)
            companies[name] = company
            SampleData._claim(company, "product.primary_product_category", category)
            sales = {
                "internal.opportunity_stage": stage, "internal.opportunity_value": value, "internal.opportunity_probability": chance,
                "internal.expected_order_date": None if days is None else (today + timedelta(days=days)).isoformat(),
                "internal.po_status": "PO received" if stage == "Won" else None,
            }
            for key, entry in sales.items():
                if entry is not None:
                    ProfileService.set_value(company, SampleData._field(key), entry, actor=owner)
        return companies

    @staticmethod
    def _scores(companies: dict, scorer) -> None:
        for name, *_, score in COMPANIES:
            if score is not None:
                rationale = "Sample figure, as typed into the frontend pages"
                ScoringEngine.score_manually(
                    companies[name].pk, scorer, {dimension: (score, rationale) for dimension in ScoreDimension.values},
                    recommended_product="Sample: linen cushion covers" if score >= 70 else None,
                    recommended_next_action="SEND_SAMPLE" if score >= 70 else "RESEARCH_GAP",
                )
        ScoringEngine.score_company(companies[THIN].pk)

    @staticmethod
    def _contacts(companies: dict, users: dict) -> Contact:
        return Contact.create(
            companies["Westfield Home"].pk, "James Davis", users[SALES].pk, job_title="VP Procurement",
            email="james.davis@westfieldhome.example",
        )

    @staticmethod
    def _evidence(companies: dict) -> None:
        """All five verification statuses, a restricted source, an open conflict and open gaps."""
        for source_type, page in ((SourceType.OFFICIAL_COMPANY, "model"), (SourceType.GOVERNMENT_REGISTRY, "registry"), (SourceType.NEWS_PRESS, "news")):
            SampleData._claim(companies["Nikko Living GmbH"], "company.business_model", "Retailer", source_type, page,
                              verification_status=VerificationStatus.VERIFIED, last_verified_at=timezone.now())
        SampleData._claim(companies["Maison Moderne"], "company.business_model", "Importer", verification_status=VerificationStatus.INFERRED)
        SampleData._claim(companies["Raum & Form GmbH"], "company.business_model", "Distributor", SourceType.NEWS_PRESS, "restricted",
                          compliance=ComplianceStatus.RESTRICTED)
        SampleData._claim(companies["Nordic Nest AB"], "company.status", "Active", SourceType.OFFICIAL_COMPANY, "status")
        SampleData._claim(companies["Nordic Nest AB"], "company.status", "Dissolved", SourceType.NEWS_PRESS, "report")
        for name, key, reason, text in (
            ("Westfield Home", "company.business_model", GapReason.UNKNOWN, "Sample gap: business model not found"),
            ("Alpine Living", "channels.marketplaces", GapReason.NEEDS_VERIFICATION, "Sample gap: marketplace listings need checking"),
        ):
            ResearchGap.objects.create(company=companies[name], field_definition=SampleData._field(key), reason=reason, description=text)

    @staticmethod
    def _work(companies: dict, users: dict, contact: Contact) -> None:
        """Notes and follow-ups: overdue, due today, upcoming, a draft and a finished one."""
        now, sales = timezone.now(), users[SALES]
        westfield = companies["Westfield Home"]
        for name, title, kind, due in (
            ("Westfield Home", "Sample: send the catalogue", ActionType.SEND_CATALOGUE, now - timedelta(days=3)),
            ("Nikko Living GmbH", "Sample: call about sizes", ActionType.CALL, now + timedelta(minutes=30)),
            ("Nordic Nest AB", "Sample: follow up on the quotation", ActionType.FOLLOW_UP, now + timedelta(days=4)),
        ):
            Action.create(companies[name].pk, title, kind, sales.pk, status=ActionStatus.OPEN, assigned_to_id=sales.pk,
                          due_at=due, priority=Priority.HIGH)
        Action.create(companies["Maison Moderne"].pk, "Sample: draft an introduction", ActionType.EMAIL, sales.pk)
        Action.log_activity(westfield.pk, ActionType.EMAIL, ActionOutcome.INTERESTED, sales.pk, title="Sample: introduction sent",
                            contact_id=contact.pk, channel=Channel.EMAIL, completed_at=now - timedelta(days=7))
        Note.create(westfield.pk, "Sample note: asked for a linen range.", sales.pk, NoteType.REQUIREMENT, contact_id=contact.pk)
        Note.create(companies["Nikko Living GmbH"].pk, "Sample note: price was a concern.", users[MANAGER].pk, NoteType.OBJECTION)

    @staticmethod
    def _suggestions(companies: dict, contact: Contact) -> None:
        """One of each type. No sample company has a confirmed identity, so recommendations carry an override reason."""
        westfield = companies["Westfield Home"]
        claim = EvidenceClaim.objects.get(company=westfield, field_definition__field_key="product.primary_product_category")
        for kind in SuggestionType.values:
            gap = kind == SuggestionType.RESEARCH_GAP
            SuggestionIntake.store(SuggestionDraft(
                company_id=westfield.pk, suggestion_type=kind, title=f"Sample: {kind.replace('_', ' ').lower()}",
                rationale="Made-up sample suggestion", dedupe_key=f"sample:{kind}", generated_by=GENERATED_BY,
                body="" if gap else "Sample text", missing_information="Sample: buying cycle unknown" if gap else "",
                contact_id=contact.pk if kind == SuggestionType.CONTACT_TO_APPROACH else None,
                evidence_claim_ids=() if gap else (claim.pk,), confidence=60,
                override_reason=None if gap else "Sample data",
            ))

    @staticmethod
    def _capabilities(manager) -> None:
        TanshuCapability.create("Home textiles", "Sample: linen cushion covers", manager.pk, materials=["Linen"], moq_min=200)
        TanshuCapability.create("Upholstery", "Sample: woven upholstery fabric", manager.pk, materials=["Cotton"], moq_min=500)
