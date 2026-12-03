"""Reads EVERYTHING GLEIF holds about one legal entity: its record, every link the record carries (parents or the reason none is
reported, children and their relationship records, securities codes, change history, issuer), every page of each, and the
readable names behind the codes. Pages are stored as received (`LegalEntityRegistryPage`) and the useful facts are then copied
into the company profile. A big entity needs many calls, so the work is done in slices and resumes where it stopped."""

import logging
import re
from datetime import timedelta

from django.utils import timezone

from tradepilot_apps.common.models import QueryOutcome
from tradepilot_apps.companies.models import Company, LegalEntity, LegalEntityRegistryPage
from tradepilot_apps.research.providers import gleif

logger = logging.getLogger(__name__)

RECORD = "record"
CALLS_PER_SLICE = 30  # about half a minute: well inside the task time limit
MAX_PAGES_PER_DATASET = 500  # 100,000 rows; a dataset larger than this is marked incomplete
WAIT_BETWEEN_SLICES = 60
REFRESH_AFTER = timedelta(days=30)
MAX_ATTEMPTS = 3  # a link that keeps failing is given up on, so it cannot hold back everything after it
CODE = re.compile(r"^[A-Za-z0-9-]{1,20}$")


def attributes(payload) -> dict:
    data = (payload or {}).get("data")
    return data.get("attributes") or {} if isinstance(data, dict) else {}


def rows(payload) -> list:
    data = (payload or {}).get("data")
    if isinstance(data, list):
        return data
    return [data] if data else []


def store_page(entity: LegalEntity, dataset: str, number: int, url: str, body: dict | None, failed_attempts: int = 0) -> LegalEntityRegistryPage:
    pagination = ((body or {}).get("meta") or {}).get("pagination") or {}
    total = pagination.get("total")
    next_url = ((body or {}).get("links") or {}).get("next") or ""
    page, _ = LegalEntityRegistryPage.objects.update_or_create(
        legal_entity=entity, dataset=dataset, page_number=number,
        defaults={"source_url": url[:1000], "payload": body, "row_count": len(rows(body)),
                  "total_rows": total if isinstance(total, int) else len(rows(body)), "next_url": next_url[:1000],
                  "failed_attempts": failed_attempts},
    )
    return page


def store_record(entity: LegalEntity, record: gleif.LeiRecord) -> None:
    """The record we already hold from a search or a parent answer: no extra call."""
    if record.raw:
        store_page(entity, RECORD, 1, record.url, {"data": record.raw})


def first_payload(entity: LegalEntity, dataset: str) -> dict | None:
    page = LegalEntityRegistryPage.objects.filter(legal_entity=entity, dataset=dataset, page_number=1).first()
    return page.payload if page else None


def payload_rows(entity: LegalEntity, dataset: str) -> list:
    pages = LegalEntityRegistryPage.objects.filter(legal_entity=entity, dataset=dataset).order_by("page_number")
    return [row for page in pages for row in rows(page.payload)]


def planned(entity: LegalEntity, base: str) -> list[tuple[str, str]]:
    """Every (dataset, first address) for this entity, worked out from what is stored so far."""
    plan = [(RECORD, f"{base}/lei-records/{entity.lei}")]
    record = first_payload(entity, RECORD)
    if record is None:
        return plan
    data = record.get("data") or {}
    for name, relationship in sorted((data.get("relationships") or {}).items()):
        for kind, url in sorted(((relationship or {}).get("links") or {}).items()):
            if isinstance(url, str):
                plan.append((f"{name}.{kind}"[:80], url))
    facts = attributes(record)
    legal_entity = facts.get("entity") or {}
    registration = facts.get("registration") or {}
    legal, headquarters = legal_entity.get("legalAddress") or {}, legal_entity.get("headquartersAddress") or {}
    codes = [
        ("registration-authority", "registration-authorities", (legal_entity.get("registeredAt") or {}).get("id")),
        ("validation-authority", "registration-authorities", (registration.get("validatedAt") or {}).get("id")),
        ("legal-form", "entity-legal-forms", (legal_entity.get("legalForm") or {}).get("id")),
        ("jurisdiction", "jurisdictions", legal_entity.get("jurisdiction")),
        ("legal-region", "regions", legal.get("region")), ("headquarters-region", "regions", headquarters.get("region")),
        ("legal-country", "countries", legal.get("country")), ("headquarters-country", "countries", headquarters.get("country")),
    ]
    plan += [(name, f"{base}/{path}/{code}") for name, path, code in codes if isinstance(code, str) and CODE.match(code)]
    issuer = (first_payload(entity, "lei-issuer.related") or {}).get("data")
    if isinstance(issuer, dict):
        for name, relationship in sorted((issuer.get("relationships") or {}).items()):
            url = ((relationship or {}).get("links") or {}).get("related")
            if isinstance(url, str):
                plan.append((f"lei-issuer.{name}"[:80], url))
    return plan


class GleifDetails:
    @staticmethod
    def run(company_id: int, legal_entity_id: int, calls: int = CALLS_PER_SLICE) -> int | None:
        """One slice. Returns the seconds to wait before the next one, or None when there is nothing more to do."""
        entity = LegalEntity.objects.filter(pk=legal_entity_id, lei__isnull=False).first()
        company = Company.objects.filter(pk=company_id, is_active=True).first()
        client = gleif.build_gleif_client()
        if entity is None or company is None or client is None:
            return None
        GleifDetails._drop_old(entity)
        guard, used, failed_now = gleif.default_gleif_guard(), 0, set()
        while True:
            wanted = GleifDetails._next(entity, client.base_url, failed_now)
            if wanted is None:
                if failed_now:
                    return WAIT_BETWEEN_SLICES  # only failed links are left: try them again later
                break
            if used >= calls:
                return WAIT_BETWEEN_SLICES
            dataset, number, url, attempts = wanted
            same = LegalEntityRegistryPage.objects.filter(legal_entity=entity, source_url=url[:1000], failed_attempts=0).first()
            if same is not None:  # two codes point to one page (for example both countries are the same): copy it, no call
                store_page(entity, dataset, number, url, same.payload)
                continue
            reply = gleif.logged_call(lambda: client.fetch(url), label=f"gleif.{dataset}"[:60], run=None, step=None, guard=guard)
            used += 1
            if reply.outcome == QueryOutcome.RATE_LIMITED:
                return WAIT_BETWEEN_SLICES
            if reply.outcome == QueryOutcome.UNAVAILABLE:
                store_page(entity, dataset, number, url, {"error": reply.status_code}, attempts + 1)
                if attempts + 1 < MAX_ATTEMPTS:
                    failed_now.add(dataset)
            elif reply.outcome == QueryOutcome.ERROR:
                store_page(entity, dataset, number, url, {"error": reply.status_code}, MAX_ATTEMPTS)  # asking again will not help
            else:
                store_page(entity, dataset, number, url, reply.body)  # NO_MATCH (404) is stored as an empty answer
        from tradepilot_apps.research.agents.legal_entity import apply_details

        apply_details(company, entity)
        logger.info("GLEIF details complete: company_id=%s legal_entity_id=%s", company_id, legal_entity_id)
        return None

    @staticmethod
    def _next(entity: LegalEntity, base: str, skip: set[str]) -> tuple[str, int, str, int] | None:
        """(dataset, page, address, failures so far) of the next page to ask for. Pages never tried come before retries."""
        stored = {}
        for page in LegalEntityRegistryPage.objects.filter(legal_entity=entity).defer("payload").order_by("page_number"):
            stored[page.dataset] = page  # ends as the last page of each dataset
        retry = None
        for dataset, url in planned(entity, base):
            if dataset in skip:
                continue
            last = stored.get(dataset)
            if last is None:
                return dataset, 1, url, 0
            if 0 < last.failed_attempts < MAX_ATTEMPTS:
                retry = retry or (dataset, last.page_number, last.source_url, last.failed_attempts)
            elif last.next_url and last.page_number < MAX_PAGES_PER_DATASET:
                return dataset, last.page_number + 1, last.next_url, 0
        return retry

    @staticmethod
    def _drop_old(entity: LegalEntity) -> None:
        cutoff = timezone.now() - REFRESH_AFTER
        old = LegalEntityRegistryPage.objects.filter(legal_entity=entity, page_number=1, updated_at__lt=cutoff).values_list("dataset", flat=True)
        LegalEntityRegistryPage.objects.filter(legal_entity=entity, dataset__in=list(old)).delete()
