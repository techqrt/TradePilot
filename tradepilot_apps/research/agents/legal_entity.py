"""The GLEIF lookup, part of the IDENTITY step: which registered legal entities carry this company's name?

A name match is not proof (GLEIF's own documentation says so), so every match is stored as a CANDIDATE link and listed in
`identity.legal_entity_candidates`. The legal name, LEI and parents are filled only when exactly one ACTIVE entity matches both
the name and the company's known country, or when a person already made that entity the PRIMARY link. Nothing is ever made
PRIMARY or VERIFIED here, a link a person REJECTED is left alone, and identity confidence is not changed. Free: no model."""

import logging
import re
from types import SimpleNamespace

from django.db import transaction
from django.utils import timezone

from tradepilot_apps.common.models import ComplianceStatus, ProviderCode, QueryOutcome, SourceType
from tradepilot_apps.common.normalizers import normalize_name
from tradepilot_apps.companies.models import (
    Company,
    CompanyAlias,
    CompanyLegalEntity,
    LegalEntity,
    LegalEntityRegistryPage,
    LegalEntityRelationship,
)
from tradepilot_apps.companies.models.company_alias import AliasType
from tradepilot_apps.companies.models.company_legal_entity import LinkType
from tradepilot_apps.companies.models.legal_entity import EntityStatus
from tradepilot_apps.companies.models.legal_entity_relationship import LegalRelationshipType
from tradepilot_apps.dictionary.models import FieldDefinition
from tradepilot_apps.evidence.models import EvidenceClaim, Source
from tradepilot_apps.research.agents.common import ClaimWriter, open_gap
from tradepilot_apps.research.models import GapReason
from tradepilot_apps.research.providers import gleif
from tradepilot_apps.research.services.handlers import source_allowed
from tradepilot_apps.research.services import gleif_details as details
from tradepilot_apps.research.services.queue import enqueue_gleif_details

logger = logging.getLogger(__name__)

F_NAME = "identity.legal_name"
F_LEI = "identity.lei"
F_CANDIDATES = "identity.legal_entity_candidates"
F_DIRECT = "identity.direct_parent_company"
F_ULTIMATE = "identity.ultimate_parent_company"
F_LEGAL_ADDRESS = "identity.legal_address"
F_HQ_ADDRESS = "identity.headquarters_address"
F_JURISDICTION = "identity.jurisdiction"
F_REGISTRATION_NUMBER = "identity.registration_number"
F_AUTHORITY = "identity.registration_authority"
F_LEGAL_FORM = "identity.legal_form"
F_ENTITY_STATUS = "identity.entity_status"
F_CATEGORY = "identity.entity_category"
F_CREATED = "identity.incorporation_date"
F_LEI_STATUS = "identity.lei_registration_status"
F_LEI_RENEWAL = "identity.lei_next_renewal_date"
F_OTHER_NAMES = "identity.other_legal_names"
F_BIC = "identity.bic_codes"
F_SUBSIDIARIES = "identity.subsidiaries"
F_CITY, F_STATE, F_OFFICE = "company.city", "company.state_province", "company.corporate_office_address"
DETAIL_KEYS = (F_LEGAL_ADDRESS, F_HQ_ADDRESS, F_JURISDICTION, F_REGISTRATION_NUMBER, F_AUTHORITY, F_LEGAL_FORM, F_ENTITY_STATUS,
               F_CATEGORY, F_CREATED, F_LEI_STATUS, F_LEI_RENEWAL, F_OTHER_NAMES, F_BIC, F_SUBSIDIARIES, F_CITY, F_STATE, F_OFFICE)
FIELD_KEYS = (F_NAME, F_LEI, F_CANDIDATES, F_DIRECT, F_ULTIMATE)
MAX_PROFILE_SUBSIDIARIES = 100  # the profile lists the first ones; every one is in the stored GLEIF pages
ALIAS_TYPES = {"PREVIOUS_LEGAL_NAME": AliasType.FORMER_NAME, "TRADING_OR_OPERATING_NAME": AliasType.TRADING_NAME}
MAX_CANDIDATES = 5
READER = "TradePilot GLEIF lookup"
# Legal-form words dropped from the END of a name before comparing, so 'Acme Inc' and 'ACME INCORPORATED' agree.
SUFFIXES = {"ltd", "limited", "llc", "inc", "incorporated", "corp", "corporation", "co", "company", "gmbh", "ag", "plc", "sa", "sas",
            "sarl", "srl", "spa", "bv", "nv", "pty", "pvt", "private", "llp", "lp", "ab", "as", "aps", "oy", "kg", "sl"}
DOTTED = re.compile(r"\b(?:[A-Za-z]\.){2,}")


def legal_words(name: str) -> list[str]:
    joined = DOTTED.sub(lambda m: m.group(0).replace(".", ""), name or "")  # 'S.A.' is one word, not 's' and 'a'
    words = normalize_name(joined).split()
    if len(words) > 1 and words[0] == "the":
        words = words[1:]
    while len(words) > 1 and words[-1] in SUFFIXES:
        words = words[:-1]
    return words


def legal_core(name: str) -> str:
    return "".join(legal_words(name))


def company_names(company: Company) -> list[str]:
    kinds = (AliasType.LEGAL_NAME, AliasType.TRADING_NAME, AliasType.FORMER_NAME)
    aliases = CompanyAlias.objects.filter(company=company, alias_type__in=kinds).values_list("value", flat=True)[:5]
    return [company.display_name, *aliases]


def known_country(company: Company) -> str:
    """The country a person typed, else the one researched value that every current claim agrees on. Empty when unknown."""
    if company.country_code:
        return company.country_code.upper()
    values = {
        str(value).upper() for value in EvidenceClaim.objects.filter(
            company=company, field_definition__field_key="company.country", superseded_by__isnull=True, value__isnull=False,
        ).values_list("value", flat=True)
    }
    return values.pop() if len(values) == 1 else ""


def matches_name(record: gleif.LeiRecord, cores: set[str]) -> bool:
    return any(legal_core(name) in cores for name in (record.legal_name, *record.other_names))


def lookup_legal_entity(context, company: Company) -> bool:
    """Returns True when evidence was stored. Never raises: GLEIF is an extra source, and a failure here must not repeat the
    paid calls of the identity step."""
    if not source_allowed(getattr(context, "run", None), ProviderCode.GLEIF):  # the person left the registry out of this run
        return False
    try:
        client = gleif.build_gleif_client()
        if client is None:
            return False
        return _lookup(context, company, client, gleif.default_gleif_guard())
    except Exception:  # noqa: BLE001
        logger.exception("GLEIF lookup failed: company_id=%s", company.pk)
        return False


def lookup_for_person(company: Company, client, guard) -> str | None:
    """The same lookup asked for by a person, outside a research run: free, and errors are not swallowed. Returns what GLEIF
    answered (a QueryOutcome), or None when the name is too short to search for."""
    context = SimpleNamespace(run=None, step=None, registry_outcome=None)
    _lookup(context, company, client, guard)
    return context.registry_outcome


def _lookup(context, company: Company, client, guard) -> bool:
    definitions = {key: FieldDefinition.get_live(key) for key in FIELD_KEYS}
    names = company_names(company)
    cores = {core for core in (legal_core(name) for name in names) if len(core) >= 3}
    if not cores:
        return False
    reply = gleif.logged_call(lambda: client.search(" ".join(legal_words(company.display_name))),
                              label="gleif.search", run=context.run, step=context.step, guard=guard)
    context.registry_outcome = reply.outcome
    if reply.outcome not in (QueryOutcome.FOUND, QueryOutcome.NO_MATCH):
        open_gap(company, definitions[F_LEI], GapReason.UNAVAILABLE, "GLEIF could not be asked; try the run again later.", context.run)
        return False
    rejected = set(CompanyLegalEntity.objects.filter(company=company, link_type=LinkType.REJECTED).values_list("legal_entity__lei", flat=True))
    primary = CompanyLegalEntity.objects.filter(company=company, link_type=LinkType.PRIMARY).values_list("legal_entity__lei", flat=True).first()
    named = [record for record in reply.records if record.lei not in rejected and (record.lei == primary or matches_name(record, cores))]
    country = known_country(company)
    matched = [record for record in named if record.lei == primary or not country or country in (record.country, record.headquarters_country)]
    if not matched:
        text = ("GLEIF lists entities with this name only in other countries." if named
                else "GLEIF's search showed no legal entity with exactly this name. Many companies have no LEI.")
        open_gap(company, definitions[F_LEI], GapReason.UNKNOWN, text, context.run)
        return False
    matched.sort(key=lambda r: (r.lei != primary, r.entity_status != "ACTIVE", r.lei))
    writer = ClaimWriter(company, context.run, READER)
    entities = {record.lei: _store_candidate(writer, company, definitions, record) for record in matched[:MAX_CANDIDATES]}

    chosen = None
    if primary:
        chosen = next((record for record in matched if record.lei == primary), None)
    elif len(matched) == 1 and country and matched[0].entity_status == "ACTIVE":
        chosen = matched[0]
    if chosen is None:
        if len(matched) > 1:
            open_gap(company, definitions[F_LEI], GapReason.AMBIGUOUS,
                     f"{len(matched)} GLEIF entities match the name; a person has to say which one is this company.", context.run)
        else:
            why = "the company's country is not known" if not country else "the entity is not ACTIVE"
            open_gap(company, definitions[F_LEI], GapReason.NEEDS_VERIFICATION, f"One GLEIF entity matches the name, but {why}.", context.run)
        return writer.stored > 0

    entity, link = entities[chosen.lei]
    for key, value in ((F_NAME, chosen.legal_name), (F_LEI, chosen.lei)):
        claim = _claim(writer, definitions[key], key, value, chosen)
        _attach(claim, entity, link)
    _store_parents(context, client, guard, writer, company, definitions, chosen, entity)
    _store_record_facts(writer, company, chosen.raw, _source(chosen.url, f"GLEIF LEI record {chosen.lei}"), _quote(chosen), entity, link)
    company_id, entity_id = company.pk, entity.pk
    transaction.on_commit(lambda: enqueue_gleif_details(company_id, entity_id))  # everything else, in the background
    return writer.stored > 0


def _quote(record: gleif.LeiRecord) -> str:
    return (f"GLEIF record {record.lei}: {record.legal_name}, {record.country or 'country not given'}, entity {record.entity_status or 'status not given'}, "
            f"LEI registration {record.registration_status or 'status not given'}")


def _source(url: str, title: str) -> Source:
    existing = Source.objects.filter(url=url, provider=ProviderCode.GLEIF).first()
    return existing or Source.objects.create(
        source_type=SourceType.REGISTRY_GLEIF, url=url, title=title, publisher="GLEIF",
        provider=ProviderCode.GLEIF, retrieved_at=timezone.now(), compliance_status=ComplianceStatus.PUBLIC_SOURCE,
        access_note="LEI data under CC0 1.0",
    )


def _claim(writer: ClaimWriter, definition, key: str, value: str, record: gleif.LeiRecord):
    source = _source(record.url, f"GLEIF LEI record {record.lei}")
    return writer.claim_from_registry(definition, key, value, source, SourceType.REGISTRY_GLEIF, _quote(record))


def _attach(claim, *rows) -> None:
    if claim is not None:
        for row in rows:
            row.evidence_claims.add(claim)


def _entity(record: gleif.LeiRecord) -> LegalEntity:
    """One row per LEI, shared by every company. An existing row is left as it is."""
    status = record.entity_status if record.entity_status in (EntityStatus.ACTIVE, EntityStatus.INACTIVE) else EntityStatus.UNKNOWN
    entity, _ = LegalEntity.objects.get_or_create(lei=record.lei, defaults={
        "legal_name": record.legal_name, "jurisdiction": record.jurisdiction or record.country or "unknown",
        "registration_number": record.registration_number, "registry_name": record.registry_id, "legal_form": record.legal_form_id,
        "entity_status": status, "registered_address": record.address,
    })
    return entity


def _store_candidate(writer: ClaimWriter, company: Company, definitions: dict, record: gleif.LeiRecord):
    entity = _entity(record)
    details.store_record(entity, record)
    link, _ = CompanyLegalEntity.objects.get_or_create(company=company, legal_entity=entity, defaults={"link_type": LinkType.CANDIDATE})
    label = f"{record.legal_name} (LEI {record.lei}{', ' + record.country if record.country else ''})"
    _attach(_claim(writer, definitions[F_CANDIDATES], F_CANDIDATES, label, record), entity, link)
    return entity, link


def _store_parents(context, client, guard, writer, company, definitions, record, entity) -> None:
    for kind, key, relationship in (("direct-parent", F_DIRECT, LegalRelationshipType.DIRECT_PARENT),
                                    ("ultimate-parent", F_ULTIMATE, LegalRelationshipType.ULTIMATE_PARENT)):
        reply = gleif.logged_call(lambda: client.parent(record.lei, kind), label=f"gleif.{kind.replace('-', '_')}",
                                  run=context.run, step=context.step, guard=guard)
        if reply.outcome == QueryOutcome.NO_MATCH:
            open_gap(company, definitions[key], GapReason.UNKNOWN,
                     "GLEIF reports no parent for this entity. That does not mean it has none.", context.run)
            continue
        if reply.outcome != QueryOutcome.FOUND or not reply.records:
            open_gap(company, definitions[key], GapReason.UNAVAILABLE, "GLEIF could not be asked about the parent.", context.run)
            continue
        parent = reply.records[0]
        if parent.lei == record.lei:
            continue
        parent_entity = _entity(parent)
        details.store_record(parent_entity, parent)
        row, _ = LegalEntityRelationship.objects.get_or_create(child=entity, parent=parent_entity, relationship_type=relationship)
        # The evidence is the answer to this entity's own parent question, so a changed parent replaces the old claim.
        source = _source(f"{record.url}/{kind}", f"GLEIF {kind.replace('-', ' ')} of LEI {record.lei}")
        claim = writer.claim_from_registry(definitions[key], key, f"{parent.legal_name} (LEI {parent.lei})", source, SourceType.REGISTRY_GLEIF,
                                           f"GLEIF reports this {kind.replace('-', ' ')} for LEI {record.lei}. {_quote(parent)}")
        _attach(claim, row, parent_entity)


# -- every fact of the record, then of the datasets --

def _address(block) -> str:
    block = block if isinstance(block, dict) else {}
    lines = block.get("addressLines") if isinstance(block.get("addressLines"), list) else []
    parts = [block.get("mailRouting"), *lines, block.get("city"), block.get("region"), block.get("postalCode"), block.get("country")]
    return ", ".join(" ".join(part.split()) for part in parts if isinstance(part, str) and part.strip())


def _day(value) -> str:
    return value[:10] if isinstance(value, str) and re.match(r"^\d{4}-\d{2}-\d{2}", value) else ""


def _is_empty(company: Company, definition) -> bool:
    return definition is not None and not EvidenceClaim.objects.filter(
        company=company, field_definition=definition, superseded_by__isnull=True, value__isnull=False).exists()


def _put(writer, definitions, key, value, source, quote, *rows) -> None:
    """One registry fact. Empty values are skipped; a field the dictionary does not have yet is a gap (from the writer)."""
    if value in (None, "", []):
        return
    _attach(writer.claim_from_registry(definitions[key], key, value, source, SourceType.REGISTRY_GLEIF, quote), *rows)


def _store_record_facts(writer, company, raw: dict, source, quote: str, entity, link) -> None:
    definitions = {key: FieldDefinition.get_live(key) for key in DETAIL_KEYS}
    facts = (raw or {}).get("attributes") or {}
    legal, registration = facts.get("entity") or {}, facts.get("registration") or {}
    headquarters = legal.get("headquartersAddress") or {}
    for key, value in (
        (F_LEGAL_ADDRESS, _address(legal.get("legalAddress"))), (F_HQ_ADDRESS, _address(headquarters)),
        (F_JURISDICTION, legal.get("jurisdiction")), (F_REGISTRATION_NUMBER, legal.get("registeredAs")),
        (F_ENTITY_STATUS, legal.get("status")), (F_CATEGORY, legal.get("category")), (F_CREATED, _day(legal.get("creationDate"))),
        (F_LEI_STATUS, registration.get("status")), (F_LEI_RENEWAL, _day(registration.get("nextRenewalDate"))),
    ):
        _put(writer, definitions, key, value, source, quote, entity)
    codes = facts.get("bic") if isinstance(facts.get("bic"), list) else []
    for code in codes[:50]:
        _put(writer, definitions, F_BIC, code, source, quote, entity)
    # The head office fills the company's own address fields only where nothing is known yet: a differently written address from
    # a second source would turn a good value into a conflict.
    for key, value in ((F_CITY, headquarters.get("city")), (F_OFFICE, _address(headquarters))):
        if _is_empty(company, definitions[key]):
            _put(writer, definitions, key, value, source, quote, entity)
    others = legal.get("otherNames") if isinstance(legal.get("otherNames"), list) else []
    for other in others[:50]:
        name = " ".join(str((other or {}).get("name") or "").split())[:255]
        if not name:
            continue
        claim = writer.claim_from_registry(definitions[F_OTHER_NAMES], F_OTHER_NAMES, name, source, SourceType.REGISTRY_GLEIF, quote)
        _attach(claim, entity)
        kind = ALIAS_TYPES.get((other or {}).get("type"))
        if kind and claim is not None:
            alias = CompanyAlias.objects.filter(company=company, alias_type=kind, normalized_value=normalize_name(name)).first()
            alias = alias or CompanyAlias.objects.create(company=company, alias_type=kind, value=name)
            alias.evidence_claims.add(claim)


def apply_details(company: Company, entity: LegalEntity) -> None:
    """After every GLEIF dataset is stored: readable names for the codes, the state name, subsidiaries and why no parent is
    reported. Safe to run again."""
    link = CompanyLegalEntity.objects.filter(company=company, legal_entity=entity).exclude(link_type=LinkType.REJECTED).first()
    if link is None:
        return
    definitions = {key: FieldDefinition.get_live(key) for key in (*FIELD_KEYS, *DETAIL_KEYS)}
    writer = ClaimWriter(company, None, READER)

    def source_of(dataset: str):
        page = LegalEntityRegistryPage.objects.filter(legal_entity=entity, dataset=dataset, page_number=1).first()
        return (_source(page.source_url, f"GLEIF {dataset} of LEI {entity.lei}"), page) if page else (None, None)

    def decoded(dataset: str, pick) -> None:
        source, page = source_of(dataset)
        if page is None:
            return
        value = " ".join(str(pick(details.attributes(page.payload)) or "").split())[:255]
        if not value:
            return
        if dataset == "registration-authority":
            LegalEntity.objects.filter(pk=entity.pk).update(registry_name=value, updated_at=timezone.now())
            _put(writer, definitions, F_AUTHORITY, value, source, f"GLEIF registration authority: {value}", entity)
        elif dataset == "legal-form":
            LegalEntity.objects.filter(pk=entity.pk).update(legal_form=value, updated_at=timezone.now())
            _put(writer, definitions, F_LEGAL_FORM, value, source, f"GLEIF legal form: {value}", entity)
        elif _is_empty(company, definitions[F_STATE]):
            _put(writer, definitions, F_STATE, value, source, f"GLEIF head office region: {value}", entity)

    decoded("registration-authority", lambda a: " - ".join(p for p in (a.get("internationalName"), a.get("internationalOrganizationName")) if p))
    decoded("legal-form", lambda a: _first_name(a.get("names"), "localName"))
    decoded("headquarters-region", lambda a: a.get("name") or _first_name(a.get("names"), "name"))

    children = details.payload_rows(entity, "direct-children.related")
    source, page = source_of("direct-children.related")
    for child in children[:MAX_PROFILE_SUBSIDIARIES]:
        record = gleif.parse_record(child, "")
        if record is not None:
            _put(writer, definitions, F_SUBSIDIARIES, f"{record.legal_name} (LEI {record.lei}{', ' + record.country if record.country else ''})",
                 source, f"GLEIF reports {record.legal_name} (LEI {record.lei}) as directly consolidated by LEI {entity.lei}", entity)
    for dataset, key in (("direct-parent.reporting-exception", F_DIRECT), ("ultimate-parent.reporting-exception", F_ULTIMATE)):
        reason = details.attributes(details.first_payload(entity, dataset)).get("reason")
        if reason and definitions[key] is not None and _is_empty(company, definitions[key]):
            open_gap(company, definitions[key], GapReason.UNKNOWN,
                     f"GLEIF: the entity reports no parent, giving the reason {reason}. That does not mean it has no owner.", None)


def _first_name(names, key: str) -> str:
    for item in names if isinstance(names, list) else []:
        if isinstance(item, dict) and item.get(key):
            return item[key]
    return ""
