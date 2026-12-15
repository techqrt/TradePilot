"""The Apollo enrichment. Company data and job postings are fetched early (by the identity step, once the run goes on) so the paid questions
ask only for what is still empty; the step itself runs last, retries what failed, and buys people. A one-value field is written only
when it has no value. Apollo is a commercial database, not proof of anything:
claims are UNVERIFIED and identity confidence is not changed. Owner decision 2026-12-15: Apollo's company text MAY go to the model, but only through the free
extraction of the company, business model, product and sourcing steps (`extraction_page`): every value must still come with a quote found in that text.

What runs: company enrichment (1 credit) and job postings (1 credit), kept as received and not bought again for 30 days. People
(1 credit each, at most APOLLO_MAX_PEOPLE_PER_COMPANY, default 5, in 30 days) ONLY for what web research did not find: a buyer, an
executive, or a work email for a decision maker. A person web research already named is asked about by name first; otherwise the free
search supplies candidates. It stops as soon as nothing is missing. With the limit at 0 the free search only says how many people Apollo
lists. Only a verified work email is stored, never a phone or a personal address, nobody marked 'do not contact', and Apollo's own
record of a person is not kept. Names are never logged."""

import hashlib
import logging
import re
from datetime import timedelta

from django.utils import timezone

from tradepilot.config import configurations
from tradepilot_apps.common.countries import country_code
from tradepilot_apps.common.models import AgentType, ComplianceStatus, ProviderCode, QueryOutcome, SourceType
from tradepilot_apps.common.normalizers import normalize_domain, normalize_email
from tradepilot_apps.companies.models import Company, CompanyProviderRecord, Contact
from tradepilot_apps.dictionary.models import FieldDefinition
from tradepilot_apps.evidence.models import ErasedPerson, EvidenceClaim, Source
from tradepilot_apps.research.agents.common import ClaimWriter, known_domain, open_gap
from tradepilot_apps.research.agents.identity import spaceless
from tradepilot_apps.research.agents.legal_entity import company_names, legal_core
from tradepilot_apps.research.agents.size_band import F_EMPLOYEE_BAND, employee_band
from tradepilot_apps.research.agents.people import F_BUYER, F_BUYER_ROLE, F_EXEC, F_EXEC_ROLE, looks_like_person_name, rank_of
from tradepilot_apps.research.models import GapReason
from tradepilot_apps.research.providers import apollo
from tradepilot_apps.research.providers.website import FetchedPage
from tradepilot_apps.research.services.handlers import StepContext, StepHandler, StepResult, register, source_allowed

logger = logging.getLogger(__name__)

READER = "TradePilot Apollo enrichment"
FRESH_FOR = timedelta(days=30)
ORGANIZATION, JOBS, PEOPLE = "organization", "job_postings", "people_enriched"
TITLES = ("procurement", "purchasing", "sourcing", "buyer", "category manager", "supply chain", "merchandising", "founder", "owner",
          "chief executive officer", "president", "managing director")
F_INDUSTRY, F_KEYWORDS, F_FOUNDED, F_PHONE = "company.industry", "company.keywords", "company.founded_year", "company.phone"
F_DESCRIPTION, F_TECHNOLOGIES, F_FUNDING, F_SYMBOL = "company.short_description", "company.technologies", "company.total_funding", "company.stock_symbol"
F_SIZE, F_REVENUE = "company.estimated_company_size", "company.estimated_annual_revenue"
F_BAND = F_EMPLOYEE_BAND
F_CITY, F_STATE, F_COUNTRY, F_ADDRESS = "company.city", "company.state_province", "company.country", "company.corporate_office_address"
F_LINKEDIN, F_TWITTER, F_FACEBOOK = "digital.company_linkedin_page", "digital.company_twitter_page", "digital.company_facebook_page"
F_JOBS, F_CONTACTS = "events.open_job_postings", "people.apollo_contacts"
F_CONTACT_PERSON, F_EMAIL = "people.contact_person", "people.email_1"
# Any of these holding an address means web research already found a way to write to somebody.
EMAIL_FIELDS = (F_EMAIL, "people.email_2", "people.email_3", "people.decision_maker_public_email", "people.public_staff_contacts")
ORGANIZATION_KEYS = (F_INDUSTRY, F_KEYWORDS, F_FOUNDED, F_PHONE, F_DESCRIPTION, F_TECHNOLOGIES, F_FUNDING, F_SYMBOL, F_SIZE, F_REVENUE,
                     F_BAND, F_CITY, F_STATE, F_COUNTRY, F_ADDRESS, F_LINKEDIN, F_TWITTER, F_FACEBOOK)
PEOPLE_KEYS = (F_BUYER, F_BUYER_ROLE, F_EXEC, F_EXEC_ROLE, F_CONTACTS, F_CONTACT_PERSON, F_EMAIL)
REFUSED = (401, 403)
LIST_CAPS = {F_KEYWORDS: 50, F_TECHNOLOGIES: 100, F_JOBS: 100}  # the profile lists the first ones; all stay in the stored record


def _text(value, size: int = 255) -> str:
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return ""
    return " ".join(str(value).split())[:size]


def _list(value) -> list:
    return value if isinstance(value, list) else []


def _phone(value) -> str:
    return _text(value.get("number"), 40) if isinstance(value, dict) else ""


def enrich(company: Company, run=None, step=None, client=None, people: bool = True) -> bool:
    """Returns True when evidence was stored. Never raises: Apollo is an extra source and must not fail a research run.
    With `people` False only the company data and the job postings are fetched (the early call; people come at the end)."""
    try:
        client = client or apollo.build_apollo_client()
        if client is None:
            return False
        return _enrich(company, run, step, client, apollo.default_apollo_guard(), people)
    except Exception:  # noqa: BLE001
        logger.exception("Apollo enrichment failed: company_id=%s", company.pk)
        return False


def _enrich(company, run, step, client, guard, people: bool = True) -> bool:
    definitions = {key: FieldDefinition.get_live(key) for key in (*ORGANIZATION_KEYS, F_JOBS, *PEOPLE_KEYS)}
    domain = known_domain(company)
    if not domain:
        open_gap(company, None, GapReason.UNAVAILABLE, "Apollo needs the company's website domain; none is known.", run)
        return False
    writer = ClaimWriter(company, run, READER)
    record = _fetch(company, ORGANIZATION, lambda: client.organization(domain), "apollo.organization", run, step, guard)
    if record is None:
        open_gap(company, definitions[F_SIZE], GapReason.UNAVAILABLE, "Apollo could not be asked about the company (see the call log).", run)
        return False
    organization = (record.payload or {}).get("organization")
    if not isinstance(organization, dict) or not _is_this_company(company, domain, organization):
        open_gap(company, definitions[F_SIZE], GapReason.AMBIGUOUS if organization else GapReason.UNKNOWN,
                 "Apollo has no company that matches both the domain and the name." , run)
        return False
    _store_organization(writer, company, definitions, domain, organization)
    organization_id = _text(organization.get("id"), 40)
    if organization_id:
        jobs = _fetch(company, JOBS, lambda: client.job_postings(organization_id), "apollo.job_postings", run, step, guard)
        if jobs is not None:
            _store_jobs(writer, company, definitions, domain, jobs.payload or {})
    if people:
        _people(writer, company, definitions, domain, client, run, step, guard)
    logger.info("Apollo enrichment done: company_id=%s claims=%s", company.pk, writer.stored)
    return writer.stored > 0


def enrich_company_data(context, company: Company) -> bool:
    """The early call, made by the identity step once the run goes on: company data and job postings, so the paid questions that
    follow ask only for what is still empty. Left out when the person's criteria leave Apollo out. People are still bought last."""
    if not source_allowed(getattr(context, "run", None), ProviderCode.APOLLO):
        return False
    return enrich(company, context.run, context.step, people=False)


def extraction_page(company: Company, run=None) -> FetchedPage | None:
    """Apollo's stored company data as text, so the free extraction of the company, business model, product and sourcing steps can read
    it like a page of the website. Owner decision 2026-12-15: this text may go to the model (it overrides the earlier rule that nothing
    from Apollo is sent to one). None when Apollo is left out of the run, holds nothing, or lists another company at the domain."""
    domain = known_domain(company)
    record = CompanyProviderRecord.objects.filter(company=company, provider_code=ProviderCode.APOLLO, dataset=ORGANIZATION).first() if domain else None
    organization = (record.payload or {}).get("organization") if record is not None else None
    if not source_allowed(run, ProviderCode.APOLLO) or not isinstance(organization, dict) or not _is_this_company(company, domain, organization):
        return None
    funding = " ".join(part for part in (_text(organization.get("total_funding_printed"), 40), _text(organization.get("latest_funding_stage"), 60)) if part)
    symbol = ":".join(part for part in (_text(organization.get("publicly_traded_exchange"), 40), _text(organization.get("publicly_traded_symbol"), 20)) if part)
    place = ", ".join(part for part in (_text(organization.get("city")), _text(organization.get("state")), _text(organization.get("country"))) if part)
    parts = (("Description", _text(organization.get("short_description"), 5000)), ("Industry", _text(organization.get("industry"))),
             ("Keywords", ", ".join(_text(item) for item in _list(organization.get("keywords"))[:30] if _text(item))),
             ("Founded", _text(organization.get("founded_year"), 4)), ("Funding", funding), ("Stock symbol", symbol), ("Location", place))
    text = "\n".join(f"{label}: {value}" for label, value in parts if value)
    if not text:
        return None
    source = _source(domain, "organizations/enrich", f"Apollo company data for {domain}")
    return FetchedPage(url=source.url, host="api.apollo.io", title=f"Apollo company data for {domain}", headings=(), text=text, links=(),
                       content_hash=hashlib.sha256(text.encode()).hexdigest(), fetched_at=record.updated_at, bytes_read=len(text),
                       origin=ProviderCode.APOLLO)


def _fetch(company, dataset: str, call, label: str, run, step, guard) -> CompanyProviderRecord | None:
    """The stored answer if it is fresh (nothing is bought twice), else one call. None when it could not be had."""
    stored = CompanyProviderRecord.objects.filter(company=company, provider_code=ProviderCode.APOLLO, dataset=dataset).first()
    if stored is not None and stored.updated_at > timezone.now() - FRESH_FOR:
        return stored
    reply = apollo.logged_call(call, label=label, run=run, step=step, guard=guard)
    if reply.outcome not in (QueryOutcome.FOUND, QueryOutcome.NO_MATCH):
        return None
    record, _ = CompanyProviderRecord.objects.update_or_create(
        company=company, provider_code=ProviderCode.APOLLO, dataset=dataset, defaults={"payload": reply.body})
    return record


def _is_this_company(company, domain: str, organization: dict) -> bool:
    if normalize_domain(_text(organization.get("primary_domain")) or "") != domain:
        return False
    theirs = legal_core(_text(organization.get("name")))
    ours = [core for core in (legal_core(name) for name in company_names(company)) if core]
    return bool(theirs) and any(theirs == core or (min(len(theirs), len(core)) >= 4 and (theirs in core or core in theirs)) for core in ours)


def _source(domain: str, dataset: str, title: str) -> Source:
    url = f"{apollo.BASE_URL}/{dataset}?domain={domain}"
    existing = Source.objects.filter(url=url, provider=ProviderCode.APOLLO).first()
    return existing or Source.objects.create(
        source_type=SourceType.ENRICHMENT_APOLLO, url=url, title=title, publisher="Apollo.io", provider=ProviderCode.APOLLO,
        retrieved_at=timezone.now(), compliance_status=ComplianceStatus.LICENSED_SOURCE,
        access_note="Apollo API terms: internal business use; not for training AI models",
    )


def _is_empty(company, definition) -> bool:
    return definition is None or not EvidenceClaim.objects.filter(
        company=company, field_definition=definition, superseded_by__isnull=True, value__isnull=False).exists()


def _put(writer, definitions, key, value, source, quote) -> None:
    """A one-value field is filled only when empty; a list field takes every item."""
    if value in (None, "", []):
        return
    definition = definitions[key]
    if definition is not None and definition.cardinality == "ONE" and not _is_empty(writer.company, definition):
        return
    if definition is not None and definition.cardinality != "ONE" and EvidenceClaim.objects.filter(
            company=writer.company, field_definition=definition, source_type=SourceType.ENRICHMENT_APOLLO,
            superseded_by__isnull=True, value=value).exists():
        return  # the early call already stored this item; the last step must not store it a second time
    writer.claim_from_registry(definition, key, value, source, SourceType.ENRICHMENT_APOLLO, quote[:500])


def _store_organization(writer, company, definitions, domain: str, organization: dict) -> None:
    source = _source(domain, "organizations/enrich", f"Apollo company data for {domain}")
    quote = f"Apollo lists {_text(organization.get('name'))} at {domain}"
    employees = organization.get("estimated_num_employees")
    revenue = _text(organization.get("annual_revenue_printed"), 40)
    founded = organization.get("founded_year")
    funding = _text(organization.get("total_funding_printed"), 40)
    stage = _text(organization.get("latest_funding_stage"), 60)
    symbol = ":".join(part for part in (_text(organization.get("publicly_traded_exchange"), 40), _text(organization.get("publicly_traded_symbol"), 20)) if part)
    country = country_code(_text(organization.get("country")))
    values = (
        (F_INDUSTRY, _text(organization.get("industry"))),
        (F_SIZE, f"{employees} employees (Apollo estimate)" if isinstance(employees, int) and not isinstance(employees, bool) else ""),
        (F_BAND, employee_band(employees) if isinstance(employees, int) else None),
        (F_REVENUE, f"{revenue} (Apollo estimate)" if revenue else ""),
        (F_FOUNDED, founded if isinstance(founded, int) and not isinstance(founded, bool) else None),
        (F_PHONE, _text(organization.get("phone"), 40) or _phone(organization.get("primary_phone"))),
        (F_DESCRIPTION, _text(organization.get("short_description"), 5000)),
        (F_FUNDING, f"{funding}{' (latest stage: ' + stage + ')' if stage else ''}" if funding else ""),
        (F_SYMBOL, symbol), (F_CITY, _text(organization.get("city"))), (F_STATE, _text(organization.get("state"))),
        (F_COUNTRY, country), (F_ADDRESS, _text(organization.get("raw_address"), 1000)),
        (F_LINKEDIN, _text(organization.get("linkedin_url"))), (F_TWITTER, _text(organization.get("twitter_url"))),
        (F_FACEBOOK, _text(organization.get("facebook_url"))),
    )
    for key, value in values:
        _put(writer, definitions, key, value, source, quote)
    for key, items in ((F_KEYWORDS, organization.get("keywords")), (F_TECHNOLOGIES, organization.get("technology_names"))):
        for item in _list(items)[:LIST_CAPS[key]]:
            _put(writer, definitions, key, _text(item), source, quote)


def _store_jobs(writer, company, definitions, domain: str, payload: dict) -> None:
    source = _source(domain, "organizations/job_postings", f"Apollo job postings for {domain}")
    for job in _list(payload.get("organization_job_postings"))[:LIST_CAPS[F_JOBS]]:
        if not isinstance(job, dict) or not _text(job.get("title")):
            continue
        place = ", ".join(part for part in (_text(job.get("city"), 60), _text(job.get("country"), 60)) if part)
        posted = _text(job.get("posted_at"), 10)
        line = _text(job.get("title"), 150) + (f" ({place})" if place else "") + (f", posted {posted}" if posted else "")
        _put(writer, definitions, F_JOBS, line, source, f"Apollo job posting: {line}")


def _blocked(company) -> tuple[set[str], set[str]]:
    rows = Contact.objects.filter(company=company, do_not_contact=True).values_list("full_name", "email")
    return {spaceless(name) for name, _ in rows if name}, {normalize_email(email) for _, email in rows if email}


def _values(company, key: str) -> list[str]:
    return [str(value) for value in EvidenceClaim.objects.filter(
        company=company, field_definition__field_key=key, superseded_by__isnull=True, value__isnull=False,
    ).order_by("claim_id").values_list("value", flat=True)]


def missing(company) -> set[str]:
    """What is still unknown about whom to talk to: 'buyer', 'executive', 'email'."""
    needs = set()
    if not _values(company, F_BUYER):
        needs.add("buyer")
    if not _values(company, F_EXEC):
        needs.add("executive")
    if not any("@" in value for key in EMAIL_FIELDS for value in _values(company, key)):
        needs.add("email")
    return needs


def _named_by_research(company) -> list[str]:
    """People web research already named as buyer or executive: asking about them by name is the surest way to their email."""
    names = []
    for key in (F_BUYER, F_EXEC):
        for value in _values(company, key):
            if looks_like_person_name(value, company.display_name) and value not in names:
                names.append(value)
    return names


def _wanted(title: str, needs: set[str]) -> bool:
    rank = rank_of(title)
    return (rank == 0 and "buyer" in needs) or (rank == 1 and "executive" in needs) or (rank <= 1 and "email" in needs)


def _people(writer, company, definitions, domain: str, client, run, step, guard) -> None:
    limit = configurations.apollo_max_people_per_company
    if limit and not missing(company):
        return  # web research found it all: nothing to buy
    done = CompanyProviderRecord.objects.filter(company=company, provider_code=ProviderCode.APOLLO, dataset=PEOPLE).first()
    recent = done is not None and done.updated_at > timezone.now() - FRESH_FOR
    asked: list[str] = list((done.payload or {}).get("asked", [])) if recent else []
    if limit and len(asked) >= limit:
        return
    names_blocked, emails_blocked = _blocked(company)
    source = _source(domain, "people/match", f"Apollo people data for {domain}")
    refusals: list[int] = []

    def buy(key: str, call, expected_name: str = "") -> bool:
        """One person. False when no more may be asked."""
        if key in asked:
            return True
        if len(asked) >= limit:
            return False
        answer = apollo.logged_call(call, label="apollo.person", run=run, step=step, guard=guard)
        if answer.status_code in REFUSED:
            refusals.append(answer.status_code)
        if answer.outcome not in (QueryOutcome.FOUND, QueryOutcome.NO_MATCH):
            return False
        asked.append(key)  # an id, or 'name:...' for a person asked about by name
        CompanyProviderRecord.objects.update_or_create(
            company=company, provider_code=ProviderCode.APOLLO, dataset=PEOPLE, defaults={"payload": {"asked": asked}})
        _store_person(writer, company, definitions, domain, source, answer, expected_name, names_blocked, emails_blocked)
        return True

    if limit and "email" in missing(company):
        for name in _named_by_research(company):
            if "email" not in missing(company):
                break
            if spaceless(name) not in names_blocked and not buy(f"name:{spaceless(name)}", lambda: client.person_by_name(name, domain), name):
                break
        if refusals:
            return _note_refusal(company, definitions, refusals[0], run)
        if not missing(company):
            return
    reply = apollo.logged_call(lambda: client.search_people(domain, TITLES), label="apollo.people_search", run=run, step=step, guard=guard)
    if reply.status_code in REFUSED:
        return _note_refusal(company, definitions, reply.status_code, run)
    if reply.outcome != QueryOutcome.FOUND:
        return
    if not limit:
        total = reply.body.get("total_entries")
        if isinstance(total, int) and total:
            open_gap(company, definitions[F_BUYER], GapReason.NEEDS_VERIFICATION,
                     f"Apollo lists {total} people with buying or leadership titles at {domain}. Fetching them is switched off.", run)
        return
    found = [p for p in _list(reply.body.get("people")) if isinstance(p, dict) and _text(p.get("id"), 40)]
    found.sort(key=lambda p: (rank_of(_text(p.get("title"))), p.get("has_email") is False))
    for candidate in found:
        needs = missing(company)
        if not needs:
            break
        if not _wanted(_text(candidate.get("title")), needs) or (needs == {"email"} and candidate.get("has_email") is False):
            continue
        person_id = _text(candidate.get("id"), 40)
        if not buy(person_id, lambda: client.person(person_id)):
            break
    if refusals:
        _note_refusal(company, definitions, refusals[0], run)


def _note_refusal(company, definitions, status: int, run) -> None:
    """Apollo said no to a people lookup (its plan or the key does not allow it): say so, or the empty field looks unexplained."""
    needs = missing(company)
    if not needs:
        return
    field = F_EMAIL if "email" in needs else F_BUYER if "buyer" in needs else F_EXEC
    open_gap(company, definitions.get(field) or FieldDefinition.get_live(field), GapReason.UNAVAILABLE,
             f"Apollo refused the people lookup (HTTP {status}): the Apollo plan or API key does not allow it. "
             f"Still missing: {', '.join(sorted(needs))}.", run)


def _store_person(writer, company, definitions, domain, source, answer, expected_name, names_blocked, emails_blocked) -> None:
    person = answer.body.get("person") if answer.outcome == QueryOutcome.FOUND else None
    refused = ("none", "low") if expected_name else ("none",)  # a name match must be better than a guess
    if not isinstance(person, dict) or person.get("match_confidence") in refused:
        return
    name, title = _text(person.get("name"), 80), _text(person.get("title"), 120)
    employer = person.get("organization") if isinstance(person.get("organization"), dict) else {}
    if not title or not looks_like_person_name(name, company.display_name) or normalize_domain(_text(employer.get("primary_domain")) or "") != domain:
        return
    if expected_name and spaceless(name) != spaceless(expected_name):
        return  # somebody else
    email = normalize_email(_text(person.get("email"))) if person.get("email_status") == "verified" else ""
    if email and not email.endswith("@" + domain):
        email = ""
    if spaceless(name) in names_blocked or (email and email in emails_blocked) or ErasedPerson.blocks(name, email):
        return
    quote = f"Apollo lists {name} as {title} at {domain}"
    first_email = bool(email) and "email" in missing(company)
    _put(writer, definitions, F_CONTACTS, ", ".join(part for part in (name, title, email) if part)[:255], source, quote)
    rank = rank_of(title)
    pair = (F_BUYER, F_BUYER_ROLE) if rank == 0 else (F_EXEC, F_EXEC_ROLE) if rank == 1 else None
    if pair and _is_empty(company, definitions[pair[0]]):
        _put(writer, definitions, pair[0], name, source, quote)
        _put(writer, definitions, pair[1], title, source, quote)
    if first_email:
        _put(writer, definitions, F_EMAIL, email, source, quote)
        _put(writer, definitions, F_CONTACT_PERSON, name, source, quote)


class ApolloHandler(StepHandler):
    agent_type = AgentType.EVIDENCE  # the last step: it adds evidence where the others found nothing

    def run(self, context: StepContext) -> StepResult:
        company = Company.objects.get(pk=context.company_id)
        return StepResult(added_evidence=enrich(company, context.run, context.step))


def register_apollo() -> None:
    register(ApolloHandler())
