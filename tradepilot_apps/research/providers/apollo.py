"""A small client for Apollo's API (docs.apollo.io, read 2026-12-03). The key goes in the `x-api-key` header and is never logged.
Credits (Apollo's pricing page): people search 0; company enrichment 1 per company; company job postings 1 per page; people enrichment
1 per person when data is found, plus 8 for a mobile phone, which is never asked for here. Apollo's terms: internal business use only,
and its data may not be used to train an AI model. Everything returned is untrusted."""

import time
from dataclasses import dataclass, field

import httpx
from django.utils import timezone

from tradepilot.config import configurations
from tradepilot_apps.common.models import ProviderCode, QueryOutcome
from tradepilot_apps.research.models import CallKind, ProviderCallLog, ProviderConfig
from tradepilot_apps.research.services.limits import ProviderGuard, default_store

BASE_URL = "https://api.apollo.io/api/v1"
CALLS_PER_MINUTE = 45  # under the 50 a minute of the smallest plan
MAX_BYTES = 8_000_000
PAID_LABELS = ("apollo.organization", "apollo.job_postings", "apollo.person")


@dataclass(frozen=True)
class ApolloReply:
    outcome: str
    status_code: int | None = None
    body: dict = field(default_factory=dict, repr=False)


class ApolloClient:
    def __init__(self, api_key: str, timeout_seconds: int = 15, transport: httpx.BaseTransport | None = None) -> None:
        self._key, self._timeout, self._transport = api_key, timeout_seconds, transport

    def organization(self, domain: str) -> ApolloReply:
        return self._call("GET", "/organizations/enrich", [("domain", domain)])

    def job_postings(self, organization_id: str) -> ApolloReply:
        if not organization_id.isalnum():
            return ApolloReply(QueryOutcome.ERROR)
        return self._call("GET", f"/organizations/{organization_id}/job_postings", [("page", "1"), ("per_page", "100")])

    def search_people(self, domain: str, titles: tuple[str, ...], per_page: int = 25) -> ApolloReply:
        params = [("q_organization_domains_list[]", domain), *[("person_titles[]", title) for title in titles], ("per_page", str(per_page))]
        return self._call("POST", "/mixed_people/api_search", params)

    def person(self, person_id: str) -> ApolloReply:
        """One person by Apollo's id. Personal emails and phone numbers are explicitly not asked for."""
        return self._call("POST", "/people/match", [("id", person_id), ("reveal_personal_emails", "false"), ("reveal_phone_number", "false")])

    def person_by_name(self, name: str, domain: str) -> ApolloReply:
        """A person our own research already named, matched at the company's domain."""
        return self._call("POST", "/people/match", [("name", name), ("domain", domain), ("reveal_personal_emails", "false"),
                                                    ("reveal_phone_number", "false")])

    def _call(self, method: str, path: str, params: list) -> ApolloReply:
        try:
            with httpx.Client(timeout=self._timeout, follow_redirects=False, trust_env=False, transport=self._transport) as client:
                response = client.request(method, BASE_URL + path, params=params,
                                          headers={"x-api-key": self._key, "Accept": "application/json", "Cache-Control": "no-cache"})
        except httpx.HTTPError:
            return ApolloReply(QueryOutcome.UNAVAILABLE)
        status = response.status_code
        if status == 404:
            return ApolloReply(QueryOutcome.NO_MATCH, status)
        if status == 429:
            return ApolloReply(QueryOutcome.RATE_LIMITED, status)
        if status >= 500:
            return ApolloReply(QueryOutcome.UNAVAILABLE, status)
        if status != 200 or len(response.content) > MAX_BYTES:
            return ApolloReply(QueryOutcome.ERROR, status)
        try:
            body = response.json()
        except ValueError:
            return ApolloReply(QueryOutcome.ERROR, status)
        return ApolloReply(QueryOutcome.FOUND, status, body) if isinstance(body, dict) else ApolloReply(QueryOutcome.ERROR, status)


def build_apollo_client() -> ApolloClient | None:
    """None while Apollo is off: it needs APOLLO_API_KEY and an ADMIN-enabled APOLLO provider."""
    if not configurations.apollo_api_key or not ProviderConfig.objects.filter(provider_code=ProviderCode.APOLLO, is_enabled=True).exists():
        return None
    return ApolloClient(configurations.apollo_api_key.reveal())


def default_apollo_guard() -> ProviderGuard:
    return ProviderGuard(default_store(), CALLS_PER_MINUTE, prefix="research:apollo")


def credits_used_today() -> int:
    midnight = timezone.now().replace(hour=0, minute=0, second=0, microsecond=0)
    return ProviderCallLog.objects.filter(
        provider_code=ProviderCode.APOLLO, created_at__gte=midnight, outcome=QueryOutcome.FOUND, prompt_label__in=PAID_LABELS).count()


def logged_call(call, *, label: str, run, step, guard: ProviderGuard) -> ApolloReply:
    """One call through the limiter and, for a paid one, the daily credit ceiling; written to the call log. A refused call sends nothing."""
    paid = label in PAID_LABELS
    if paid and credits_used_today() >= configurations.apollo_max_credits_per_day:
        return ApolloReply(QueryOutcome.RATE_LIMITED, body={"reason": "daily credit limit"})
    if guard.seconds_to_wait():
        return ApolloReply(QueryOutcome.RATE_LIMITED)
    started = time.monotonic()
    reply = call()
    guard.record(reply.outcome)
    ProviderCallLog.objects.create(
        provider_code=ProviderCode.APOLLO, endpoint_name=label, status_code=reply.status_code, outcome=reply.outcome,
        duration_ms=int((time.monotonic() - started) * 1000), run=run, step=step, kind=CallKind.FETCH, prompt_label=label,
        cost_micros=0, is_priced=False, request_summary=f"credits={1 if paid and reply.outcome == QueryOutcome.FOUND else 0}",
    )
    return reply
