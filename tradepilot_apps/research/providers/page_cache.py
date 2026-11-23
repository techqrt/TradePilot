"""Pages already read in a run, kept for an hour so the next step of the same run does not visit the site again. A site sees one
visit per run, not one per step. The cache is shared by every worker when Redis is configured. A refusal (robots, a blocked
address, a 4xx) is kept for ten minutes so a site that said no is not asked again straight away."""

import hashlib

from django.core.cache import cache

from tradepilot_apps.research.providers.website import FetchRefused, PageResult

PAGE_TTL_SECONDS = 3600
REFUSAL_TTL_SECONDS = 600


def _key(run_id: int, url: str) -> str:
    return f"research:page:{run_id}:{hashlib.sha256(url.encode()).hexdigest()[:32]}"


def get(run_id: int, url: str) -> PageResult | None:
    stored = cache.get(_key(run_id, url))
    if stored is None:
        return None
    if stored["page"] is not None:
        return PageResult(page=stored["page"])
    code, outcome = stored["refusal"]
    return PageResult(refusal=FetchRefused(code, outcome))


def put(run_id: int, url: str, result: PageResult) -> None:
    if result.page is not None:
        cache.set(_key(run_id, url), {"page": result.page, "refusal": None}, PAGE_TTL_SECONDS)
    elif result.refusal is not None:
        cache.set(_key(run_id, url), {"page": None, "refusal": (result.refusal.code, result.refusal.outcome)}, REFUSAL_TTL_SECONDS)
