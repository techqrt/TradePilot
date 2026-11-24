import logging
import time

from tradepilot.config import configurations
from tradepilot_apps.common.exceptions import BusinessRuleError
from tradepilot_apps.common.models import ProviderCode
from tradepilot_apps.research.models import CallKind, ProviderCallLog, ProviderConfig
from tradepilot_apps.research.providers.base import GroundedAnswer, ResearchProvider, TextAnswer
from tradepilot_apps.research.providers.gemini import GeminiProvider
from tradepilot_apps.research.providers.pricing import cost_micros

logger = logging.getLogger(__name__)

PROVIDER_CODE = ProviderCode.LLM_WEB_SEARCH


class ResearchDisabled(BusinessRuleError):
    """Research cannot run: the key or model is not set, or an ADMIN has not enabled the provider."""


def build_provider() -> ResearchProvider:
    if not configurations.gemini_api_key or not configurations.gemini_model:
        raise ResearchDisabled("Research is off: set GEMINI_API_KEY and GEMINI_MODEL")
    return GeminiProvider(
        api_key=configurations.gemini_api_key.reveal(), model=configurations.gemini_model,
        timeout_seconds=configurations.gemini_timeout_seconds,
    )


class ResearchGateway:
    """The one way research code talks to a provider: checks that research is switched on, makes the call, times it and
    writes a `ProviderCallLog` row. The row says which model, how long, the outcome and the size of the request, never
    the prompt, the answer, a key or any company data."""

    def __init__(self, provider: ResearchProvider | None = None, require_enabled: bool = True) -> None:
        self._provider = provider
        self._require_enabled = require_enabled

    def ask(self, prompt: str, *, research_question=None, fields_asked: int = 0, run=None, step=None, label: str = "") -> GroundedAnswer:
        """A grounded search (paid per search the model runs)."""
        provider = self._ready()
        started = time.monotonic()
        answer = provider.search(prompt)
        self._log(provider, CallKind.SEARCH, answer, started, prompt, research_question, fields_asked, run, step, label,
                  citations=len(answer.citations), searches=len(answer.search_queries))
        return answer

    def ask_text(self, prompt: str, *, research_question=None, fields_asked: int = 0, run=None, step=None, label: str = "",
                 max_output_tokens: int | None = None) -> TextAnswer:
        """A plain call with no web search (tokens only)."""
        provider = self._ready()
        started = time.monotonic()
        answer = provider.generate(prompt) if max_output_tokens is None else provider.generate(prompt, max_output_tokens)
        self._log(provider, CallKind.TEXT, answer, started, prompt, research_question, fields_asked, run, step, label, citations=0, searches=0)
        return answer

    def _ready(self) -> ResearchProvider:
        if self._require_enabled and not ProviderConfig.objects.filter(provider_code=PROVIDER_CODE, is_enabled=True).exists():
            raise ResearchDisabled("Research is off: an ADMIN must enable the LLM web search provider")
        return self._provider or build_provider()

    @staticmethod
    def _log(provider, kind: str, answer, started: float, prompt: str, research_question, fields_asked: int, run, step, label: str,
             citations: int, searches: int) -> None:
        duration_ms = int((time.monotonic() - started) * 1000)
        micros, priced = cost_micros(provider.model, answer.tokens_in, answer.tokens_out, searches)
        ProviderCallLog.objects.create(
            provider_code=PROVIDER_CODE, research_question=research_question, endpoint_name=f"{provider.name}:{provider.model}:{kind.lower()}",
            status_code=answer.status_code, outcome=answer.outcome, duration_ms=duration_ms,
            run=run, step=step, kind=kind, prompt_label=label[:60], tokens_in=answer.tokens_in, tokens_out=answer.tokens_out,
            searches=searches, cost_micros=micros, is_priced=priced,
            request_summary=(
                f"prompt_chars={len(prompt)} fields_asked={fields_asked} citations={citations} "
                f"tokens_in={answer.tokens_in} tokens_out={answer.tokens_out}"
            ),
        )
        logger.info(
            "Research call: provider=%s model=%s kind=%s label=%s outcome=%s duration_ms=%s citations=%s cost_micros=%s",
            provider.name, provider.model, kind.lower(), label, answer.outcome, duration_ms, citations, micros,
        )
