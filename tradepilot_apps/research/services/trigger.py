import logging

from django.conf import settings
from django.db import transaction

from tradepilot.config import configurations
from tradepilot_apps.research.models import ProviderConfig
from tradepilot_apps.research.providers.gateway import PROVIDER_CODE
from tradepilot_apps.research.services.handlers import planned_agents
from tradepilot_apps.research.services.runs import ResearchRuns

logger = logging.getLogger(__name__)

AUTO_CONTINUE_REASON = "Automatic run on create: identity is confirmed by a person later; evidence stays UNVERIFIED"


def not_ready_reason(automatic: bool = True) -> str | None:
    """Why research cannot start right now, or None when it can. Checked on every company create, so it is cheap.
    `automatic=False` is for a person asking for a run: the switch for research on create does not apply to them."""
    if automatic and not configurations.research_auto_on_create:
        return "automatic research on create is switched off (RESEARCH_AUTO_ON_CREATE)"
    if not configurations.gemini_api_key or not configurations.gemini_model:
        return "GEMINI_API_KEY and GEMINI_MODEL are not set"
    if not getattr(settings, "RESEARCH_QUEUE_AVAILABLE", False):
        return "no queue is configured (REDIS_URL)"
    if not planned_agents():
        return "no research steps exist yet"
    if not ProviderConfig.objects.filter(provider_code=PROVIDER_CODE, is_enabled=True).exists():
        return "the research provider is not enabled"
    return None


class ResearchTrigger:
    @staticmethod
    def company_created(company_id: int, user_id: int, criteria=None) -> None:
        """Called by the company create endpoint. Starts research after the create has committed. It never raises and never
        waits: a company is created whether or not research can run."""
        try:
            reason = not_ready_reason()
            if reason:
                logger.info("Research not started for company_id=%s: %s", company_id, reason)
                return
            transaction.on_commit(lambda: ResearchTrigger._start(company_id, user_id, criteria))
        except Exception:  # noqa: BLE001 - research must never break the create
            logger.exception("Could not schedule research for company_id=%s", company_id)

    @staticmethod
    def _start(company_id: int, user_id: int, criteria=None) -> None:
        try:
            reason = AUTO_CONTINUE_REASON if configurations.research_auto_continue_unconfirmed else None
            ResearchRuns.start(company_id, user_id, identity_override_reason=reason, criteria=criteria)
        except Exception:  # noqa: BLE001
            logger.exception("Could not start research for company_id=%s", company_id)
