"""Entity resolution: which real legal entity a company is. A person confirms or rejects the entities linked to a company.

Matches are explained with reasons, never a percentage. Confirming records the decision and marks the identity resolved; it
copies nothing into the profile. Values research already took from an entity are not removed when it is rejected or replaced."""

from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from tradepilot.config import configurations
from tradepilot.constants import Constants
from tradepilot_apps.accounts.models import User
from tradepilot_apps.accounts.permissions import MANAGER_ROLES
from tradepilot_apps.common.exceptions import BusinessRuleError, NotFoundError, ProviderUnavailableError
from tradepilot_apps.common.models import QueryOutcome, VerificationStatus
from tradepilot_apps.companies.access import assert_can_edit
from tradepilot_apps.companies.models import Company, CompanyLegalEntity, LinkType
from tradepilot_apps.companies.models.legal_entity import EntityStatus
from tradepilot_apps.intake.models import InputType, IntakeRecord
from tradepilot_apps.research.agents import legal_entity as registry
from tradepilot_apps.research.models import GapReason, GapStatus, ResearchGap
from tradepilot_apps.research.providers import gleif
from tradepilot_apps.research.services import gleif_details as details

NEEDS_REVIEW, NO_CANDIDATES, RESOLVED = "NEEDS_REVIEW", "NO_CANDIDATES", "RESOLVED"
STATES = (NEEDS_REVIEW, NO_CANDIDATES, RESOLVED)
SORTABLE = ("display_name", "created_at", "candidate_count", "identity_confidence")
COMPANY_COLUMNS = ["company_id", "display_name", "primary_domain", "country_code", "owner_id", "owner__name",
                   "identity_confidence", "created_at"]


class ResolutionQueue:
    """Every active company with where its identity stands. Resolved: a person confirmed an entity, or the identity confidence
    reached the threshold. Otherwise it needs review when there are candidates to look at."""

    @staticmethod
    def rows(*, user_id: int, search_key: str = "", from_date=None, to_date=None, named_filters: dict | None = None,
             state: str | None = None, sort_column: str = "display_name", descending: bool = False) -> list[dict]:
        companies = Company.get_all(COMPANY_COLUMNS, search_key=search_key, from_date=from_date, to_date=to_date,
                                    named_filters=named_filters)
        ids = [company["company_id"] for company in companies]
        links = CompanyLegalEntity.objects.filter(company_id__in=ids)
        counts = dict(links.filter(link_type=LinkType.CANDIDATE).order_by().values_list("company_id").annotate(total=Count("pk")))
        confirmed = {link["company_id"]: link for link in links.filter(link_type=LinkType.PRIMARY).values(
            "company_id", "legal_entity_id", "legal_entity__legal_name", "legal_entity__lei")}
        imported = ResolutionQueue._imports(ids, user_id)
        rows = [ResolutionQueue._row(company, counts.get(company["company_id"], 0), confirmed.get(company["company_id"]),
                                     imported.get(company["company_id"], (None, None))) for company in companies]
        if state:
            rows = [row for row in rows if row["state"] == state]
        return ResolutionQueue._sorted(rows, sort_column, descending)

    @staticmethod
    def _imports(company_ids: list[int], user_id: int) -> dict[int, tuple]:
        """company id -> (file name, row number) it was imported from. A file name is shown only to those who may see the
        upload (its uploader, a MANAGER or an ADMIN)."""
        user = User.get_active(user_id)
        sees_all = user is not None and user.role in MANAGER_ROLES
        found: dict[int, tuple] = {}
        records = IntakeRecord.objects.filter(company_id__in=company_ids, input_type=InputType.IMPORT_ROW, batch__isnull=False)
        for company_id, name, owner, extracted in records.order_by("intake_id").values_list(
                "company_id", "batch__file_name", "batch__created_by_id", "extracted"):
            found[company_id] = (name if sees_all or owner == user_id else None, (extracted or {}).get("rowNumber"))
        return found

    @staticmethod
    def _row(company: dict, candidates: int, confirmed: dict | None, imported: tuple) -> dict:
        confidence = company["identity_confidence"]
        if confirmed or (confidence is not None and confidence >= configurations.identity_confidence_threshold):
            state = RESOLVED
        else:
            state = NEEDS_REVIEW if candidates else NO_CANDIDATES
        return {
            **company, "state": state, "candidate_count": candidates,
            "confirmed_legal_entity_id": confirmed["legal_entity_id"] if confirmed else None,
            "confirmed_legal_name": confirmed["legal_entity__legal_name"] if confirmed else None,
            "confirmed_lei": confirmed["legal_entity__lei"] if confirmed else None,
            "import_file_name": imported[0], "import_row_number": imported[1],
        }

    @staticmethod
    def _sorted(rows: list[dict], column: str, descending: bool) -> list[dict]:
        """Unknown values come last whichever way the list is sorted; equal values stay in name order."""
        rows = sorted(rows, key=lambda row: (row["display_name"].casefold(), row["company_id"]))
        if column == "display_name":
            return rows[::-1] if descending else rows
        known = [row for row in rows if row[column] is not None]
        known.sort(key=lambda row: row[column], reverse=descending)
        return known + [row for row in rows if row[column] is None]


class MatchReasons:
    """Why a legal entity may be this company. Each reason is true, false, or null when there is nothing to compare."""

    def __init__(self, company: Company) -> None:
        self.cores = {core for core in (registry.legal_core(name) for name in registry.company_names(company)) if core}
        self.country = registry.known_country(company)

    def for_entity(self, entity) -> tuple[list[str], dict]:
        """(the entity's other names, the reasons)."""
        record = gleif.parse_record((details.first_payload(entity, details.RECORD) or {}).get("data"), "")
        others = list(record.other_names) if record else []
        countries = {code for code in (record.country, record.headquarters_country) if code} if record else set()
        return others, {
            "nameMatches": any(registry.legal_core(name) in self.cores for name in (entity.legal_name, *others)) if self.cores else None,
            "countryMatches": self.country in countries if self.country and countries else None,
            "entityActive": None if entity.entity_status == EntityStatus.UNKNOWN else entity.entity_status == EntityStatus.ACTIVE,
            "registrationIssued": record.registration_status == "ISSUED" if record and record.registration_status else None,
        }


class EntityDecisions:
    """The company's creator, its sales owner, a MANAGER or an ADMIN decides."""

    @staticmethod
    def _company(company_id: int, user_id: int) -> Company:
        company = Company.get_active(company_id)
        if company is None:
            raise NotFoundError("Company not found")
        assert_can_edit(user_id, company.created_by_id, company.owner_id)
        return company

    @staticmethod
    def _link(company: Company, legal_entity_id: int) -> CompanyLegalEntity:
        link = CompanyLegalEntity.objects.filter(company=company, legal_entity_id=legal_entity_id).first()
        if link is None:
            raise NotFoundError(Constants.entity_not_linked)
        return link

    @staticmethod
    def _decide(link: CompanyLegalEntity, link_type: str, status: str, user_id: int | None, note: str) -> None:
        link.link_type, link.verification_status = link_type, status
        link.decided_by_id, link.decided_at = user_id, timezone.now() if user_id else None
        link.decision_note = note.strip()
        link.save()

    @staticmethod
    def confirm(company_id: int, legal_entity_id: int, user_id: int, note: str = "") -> None:
        """This is the company. A previously confirmed entity goes back to being a candidate."""
        company = EntityDecisions._company(company_id, user_id)
        with transaction.atomic():
            link = EntityDecisions._link(company, legal_entity_id)
            if link.link_type == LinkType.PRIMARY:
                raise BusinessRuleError(Constants.entity_already_confirmed)
            for previous in CompanyLegalEntity.objects.filter(company=company, link_type=LinkType.PRIMARY):
                EntityDecisions._decide(previous, LinkType.CANDIDATE, VerificationStatus.UNVERIFIED, None, "")
            EntityDecisions._decide(link, LinkType.PRIMARY, VerificationStatus.USER_PROVIDED, user_id, note)
            confidence = max(company.identity_confidence or 0, configurations.identity_confidence_threshold)
            Company.record_identity(company.pk, confidence, resolved=True)
            for gap in ResearchGap.objects.filter(
                    company=company, field_definition__isnull=True, reason=GapReason.BELOW_THRESHOLD, status=GapStatus.OPEN):
                gap.status = GapStatus.RESOLVED
                gap.save()

    @staticmethod
    def reject(company_id: int, legal_entity_id: int, user_id: int, note: str = "") -> None:
        """This is not the company: research does not propose it again. Rejecting the confirmed one withdraws the identity."""
        company = EntityDecisions._company(company_id, user_id)
        with transaction.atomic():
            link = EntityDecisions._link(company, legal_entity_id)
            if link.link_type == LinkType.REJECTED:
                raise BusinessRuleError(Constants.entity_already_rejected)
            was_confirmed = link.link_type == LinkType.PRIMARY
            EntityDecisions._decide(link, LinkType.REJECTED, VerificationStatus.UNVERIFIED, user_id, note)
            if was_confirmed:
                Company.clear_identity(company.pk)

    @staticmethod
    def lookup(company_id: int, user_id: int) -> str:
        """Asks GLEIF about this company now. Not wrapped in a transaction: no database lock is held while GLEIF answers."""
        company = EntityDecisions._company(company_id, user_id)
        client = gleif.build_gleif_client()
        if client is None:
            raise BusinessRuleError(Constants.gleif_off)
        guard = gleif.default_gleif_guard()
        if guard.seconds_to_wait():
            raise ProviderUnavailableError(Constants.gleif_busy)
        outcome = registry.lookup_for_person(company, client, guard)
        if outcome is None:
            raise BusinessRuleError(Constants.gleif_name_too_short)
        if outcome not in (QueryOutcome.FOUND, QueryOutcome.NO_MATCH):
            raise ProviderUnavailableError(Constants.gleif_busy)
        return outcome
