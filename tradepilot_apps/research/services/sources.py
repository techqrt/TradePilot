"""The list of research sources with their real state. Read-only: a source is switched on in the admin site, never from here.
The four with an adapter get their state from configuration, the stored provider settings and the call log. The rest are a fixed
catalogue of sources nobody has built an adapter for yet. A key is never returned, only whether one is set."""

from datetime import timedelta

from django.db.models import Count, Max
from django.utils import timezone

from tradepilot.config import configurations
from tradepilot_apps.common.models import ProviderCode
from tradepilot_apps.research.models import ProviderCallLog, ProviderConfig

AVAILABLE, DISABLED, NEEDS_SETUP, NO_ADAPTER = "AVAILABLE", "DISABLED", "NEEDS_SETUP", "NO_ADAPTER"
STATES = (AVAILABLE, DISABLED, NEEDS_SETUP, NO_ADAPTER)
USAGE_DAYS = 30

# (source key, name, what it gives). The first four are the sources with an adapter, in the order a run uses them.
SOURCES = (
    (ProviderCode.LLM_WEB_SEARCH, "Web search (Gemini)",
     "Google-grounded search answers with cited pages: company facts, retail partners, news, competitors, trade fairs. Paid per search."),
    (ProviderCode.WEBSITE_FETCH, "Company website and documents",
     "Reads the company's own public web pages and PDFs, obeying robots.txt. No cost."),
    (ProviderCode.GLEIF, "GLEIF legal entity registry",
     "Legal name, LEI, registration facts, address and parents of legal entities. Free public data (CC0)."),
    (ProviderCode.APOLLO, "Apollo",
     "Company data and job postings. People search needs a paid plan (refused on the Free plan we tested)."),
)
CATALOGUE = (
    ("UN_COMTRADE", "UN Comtrade", "Country-level trade statistics. No adapter yet."),
    ("TRADE_DATA", "Trade data (shipment records)", "Shipments per importer and supplier. Needs a provider with confirmed access and licence."),
    ("GOVERNMENT_REGISTRIES", "Government and company registries", "National company registers. No adapter yet."),
    ("LINKEDIN", "LinkedIn and public profiles", "Access is restricted by their terms. No adapter."),
    ("B2B_DIRECTORIES_TRADE_FAIRS", "B2B directories and trade fairs", "Directory and exhibitor lists. No adapter yet."),
    ("RETAILER_SITES", "Retailer and e-commerce sites", "Seller pages of retailers. No adapter yet."),
    ("NEWS_SOCIAL_OSINT", "News, social and open-source intelligence", "Needs a policy review before any adapter."),
)


def _set_up(code: str) -> bool:
    """Whether the server has what the source needs. Says nothing about the key itself."""
    if code == ProviderCode.LLM_WEB_SEARCH:
        return bool(configurations.gemini_api_key) and bool(configurations.gemini_model)
    if code == ProviderCode.GLEIF:
        return configurations.gleif_base_url.startswith("https://")
    if code == ProviderCode.APOLLO:
        return bool(configurations.apollo_api_key)
    return True  # the website reader needs no key


class SourceList:
    @staticmethod
    def rows(*, state: str | None = None, search_key: str = "", descending: bool = False) -> list[dict]:
        settings = {row.provider_code: row for row in ProviderConfig.objects.all()}
        since = timezone.now() - timedelta(days=USAGE_DAYS)
        usage = {row["provider_code"]: row for row in ProviderCallLog.objects.values("provider_code").annotate(last=Max("created_at")).order_by()}
        recent = dict(ProviderCallLog.objects.filter(created_at__gte=since).values_list("provider_code").annotate(total=Count("pk")).order_by())
        rows = [SourceList._adapter_row(code, name, text, settings.get(code), usage.get(code), recent.get(code, 0))
                for code, name, text in SOURCES]
        rows += [SourceList._catalogue_row(key, name, text) for key, name, text in CATALOGUE]
        if state:
            rows = [row for row in rows if row["state"] == state]
        needle = search_key.strip().casefold()
        if needle:
            rows = [row for row in rows if needle in row["name"].casefold() or needle in row["description"].casefold()]
        return sorted(rows, key=lambda row: row["name"].casefold(), reverse=True) if descending else rows

    @staticmethod
    def _adapter_row(code: str, name: str, text: str, config: ProviderConfig | None, usage: dict | None, recent: int) -> dict:
        always_on = code == ProviderCode.WEBSITE_FETCH  # the reader has no switch; the others are switched on by an ADMIN
        enabled = True if always_on else bool(config and config.is_enabled)
        state = NEEDS_SETUP if not _set_up(code) else (AVAILABLE if enabled else DISABLED)
        return {
            "source_key": str(code), "name": name, "description": text, "state": state, "provider_code": str(code),
            "is_enabled": enabled, "access_verified": None if always_on else bool(config and config.access_verified),
            "access_verified_at": config.access_verified_at if config else None,
            "rate_limit_per_minute": config.rate_limit_per_minute if config else None,
            "terms_url": config.terms_url if config else None, "license_notes": config.license_notes if config else "",
            "calls_last_30_days": recent, "last_call_at": usage["last"] if usage else None,
        }

    @staticmethod
    def _catalogue_row(key: str, name: str, text: str) -> dict:
        return {
            "source_key": key, "name": name, "description": text, "state": NO_ADAPTER, "provider_code": None, "is_enabled": None,
            "access_verified": None, "access_verified_at": None, "rate_limit_per_minute": None, "terms_url": None,
            "license_notes": "", "calls_last_30_days": None, "last_call_at": None,
        }
