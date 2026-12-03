"""A small client for GLEIF's public LEI API (https://api.gleif.org/api/v1). No key, data under CC0, 60 requests a minute per user
(GLEIF API documentation, read 2026-12-03). Only a company's name is ever sent. A provider-side problem is an outcome, never an
exception, and everything returned is untrusted text: shapes are checked and strings are cut to size."""

import re
import time
from dataclasses import dataclass, field
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx

from tradepilot.config import configurations
from tradepilot_apps.common.models import ProviderCode, QueryOutcome
from tradepilot_apps.research.models import CallKind, ProviderCallLog, ProviderConfig
from tradepilot_apps.research.services.limits import ProviderGuard, default_store

MAX_BYTES = 8_000_000
SEARCH_PAGE_SIZE = 50
DATA_PAGE_SIZE = 200
# Links that return a list. Only these get a page size: GLEIF answered a single-record link with a page size with HTTP 500.
LIST_LINKS = {"isins", "field-modifications", "direct-children", "ultimate-children", "direct-child-relationships",
              "ultimate-child-relationships", "jurisdictions", "fund-jurisdictions"}
CALLS_PER_MINUTE = 50  # kept under GLEIF's 60
LEI = re.compile(r"^[A-Z0-9]{18}[0-9]{2}$")


@dataclass(frozen=True)
class LeiRecord:
    lei: str
    legal_name: str
    other_names: tuple[str, ...]
    jurisdiction: str
    country: str
    headquarters_country: str
    address: str
    registration_number: str
    registry_id: str
    legal_form_id: str
    entity_status: str
    registration_status: str
    url: str
    raw: dict = field(default_factory=dict, compare=False, repr=False)  # the item exactly as GLEIF sent it


@dataclass(frozen=True)
class GleifReply:
    outcome: str
    records: tuple[LeiRecord, ...] = ()
    status_code: int | None = None
    body: dict | None = field(default=None, compare=False, repr=False)


def _text(value, size: int = 255) -> str:
    return " ".join(value.split())[:size] if isinstance(value, str) else ""


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def parse_record(item, base_url: str) -> LeiRecord | None:
    attributes = _dict(_dict(item).get("attributes"))
    entity, registration = _dict(attributes.get("entity")), _dict(attributes.get("registration"))
    lei = _text(attributes.get("lei")).upper()
    name = _text(_dict(entity.get("legalName")).get("name"))
    if not LEI.match(lei) or not name:
        return None
    legal, headquarters = _dict(entity.get("legalAddress")), _dict(entity.get("headquartersAddress"))
    lines = legal.get("addressLines") if isinstance(legal.get("addressLines"), list) else []
    address = ", ".join(part for part in [*(_text(line) for line in lines), _text(legal.get("city")), _text(legal.get("postalCode")), _text(legal.get("country"))] if part)
    others = entity.get("otherNames") if isinstance(entity.get("otherNames"), list) else []
    return LeiRecord(
        lei=lei, legal_name=name, other_names=tuple(n for n in (_text(_dict(o).get("name")) for o in others[:20]) if n),
        jurisdiction=_text(entity.get("jurisdiction")), country=_text(legal.get("country"), 2).upper(),
        headquarters_country=_text(headquarters.get("country"), 2).upper(), address=address[:1000],
        registration_number=_text(entity.get("registeredAs")), registry_id=_text(_dict(entity.get("registeredAt")).get("id")),
        legal_form_id=_text(_dict(entity.get("legalForm")).get("id")), entity_status=_text(entity.get("status"), 20).upper(),
        registration_status=_text(registration.get("status"), 30).upper(), url=f"{base_url}/lei-records/{lei}", raw=item,
    )


class GleifClient:
    def __init__(self, base_url: str, timeout_seconds: int = 10, user_agent: str = "TradePilot", transport: httpx.BaseTransport | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self._timeout, self._agent, self._transport = timeout_seconds, user_agent, transport

    def search(self, name: str) -> GleifReply:
        return self._get("/lei-records", {"filter[entity.legalName]": name, "page[size]": str(SEARCH_PAGE_SIZE)})

    def parent(self, lei: str, kind: str) -> GleifReply:
        """`kind` is 'direct-parent' or 'ultimate-parent'. GLEIF answers 404 when no parent is reported."""
        if not LEI.match(lei) or kind not in ("direct-parent", "ultimate-parent"):
            return GleifReply(QueryOutcome.ERROR)
        return self._get(f"/lei-records/{lei}/{kind}", {})

    def fetch(self, url: str) -> GleifReply:
        """Any GLEIF address (a link out of a record, or a next page). Only addresses under the configured base are asked."""
        if not url.startswith(self.base_url + "/") or ".." in url:
            return GleifReply(QueryOutcome.ERROR)
        listing = "?" not in url and url.rstrip("/").rsplit("/", 1)[-1] in LIST_LINKS
        params = {"page[size]": str(DATA_PAGE_SIZE)} if listing else {}
        reply = self._get(url[len(self.base_url):], params)
        if reply.status_code == 400 and "sort=" in url:  # GLEIF's own next-page link can carry a sort it then refuses
            parts = urlsplit(url)
            query = urlencode([(key, value) for key, value in parse_qsl(parts.query) if key != "sort"])
            reply = self._get(urlunsplit(parts._replace(query=query))[len(self.base_url):], {})
        return reply

    def _get(self, path: str, params: dict) -> GleifReply:
        try:
            with httpx.Client(timeout=self._timeout, follow_redirects=False, trust_env=False, transport=self._transport) as client:
                response = client.get(self.base_url + path, params=params or None, headers={"Accept": "application/vnd.api+json", "User-Agent": self._agent})
        except httpx.HTTPError:
            return GleifReply(QueryOutcome.UNAVAILABLE)
        status = response.status_code
        if status == 404:
            return GleifReply(QueryOutcome.NO_MATCH, status_code=status)
        if status == 429:
            return GleifReply(QueryOutcome.RATE_LIMITED, status_code=status)
        if status >= 500:
            return GleifReply(QueryOutcome.UNAVAILABLE, status_code=status)
        if status != 200 or len(response.content) > MAX_BYTES:
            return GleifReply(QueryOutcome.ERROR, status_code=status)
        try:
            body = response.json()
            data = body["data"]
        except (ValueError, KeyError, TypeError):
            return GleifReply(QueryOutcome.ERROR, status_code=status)
        items = data if isinstance(data, list) else [data]
        records = tuple(record for record in (parse_record(item, self.base_url) for item in items) if record is not None)
        return GleifReply(QueryOutcome.FOUND if items and data else QueryOutcome.NO_MATCH, records, status, body)


def build_gleif_client() -> GleifClient | None:
    """None while GLEIF is off: it needs an https GLEIF_BASE_URL and an ADMIN-enabled GLEIF provider."""
    base = configurations.gleif_base_url.strip()
    if not base.startswith("https://") or not ProviderConfig.objects.filter(provider_code=ProviderCode.GLEIF, is_enabled=True).exists():
        return None
    return GleifClient(base, configurations.website_fetch_timeout_seconds, configurations.website_fetch_user_agent)


def default_gleif_guard() -> ProviderGuard:
    return ProviderGuard(default_store(), CALLS_PER_MINUTE, prefix="research:gleif")


def logged_call(call, *, label: str, run, step, guard: ProviderGuard) -> GleifReply:
    """One call through the shared limiter, written to the call log (free, so cost 0). When the limiter says wait, nothing is
    sent and the reply is RATE_LIMITED."""
    if guard.seconds_to_wait():
        return GleifReply(QueryOutcome.RATE_LIMITED)
    started = time.monotonic()
    reply = call()
    guard.record(reply.outcome)
    ProviderCallLog.objects.create(
        provider_code=ProviderCode.GLEIF, endpoint_name=label, status_code=reply.status_code, outcome=reply.outcome,
        duration_ms=int((time.monotonic() - started) * 1000), run=run, step=step, kind=CallKind.FETCH, prompt_label=label,
        cost_micros=0, is_priced=True, request_summary=f"records={len(reply.records)}",
    )
    return reply
