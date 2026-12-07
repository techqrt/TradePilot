from abc import ABC, abstractmethod
from dataclasses import dataclass

from tradepilot_apps.common.models import AgentType, ProviderCode, QueryOutcome
from tradepilot_apps.research.providers.base import GroundedAnswer, TextAnswer


class RetryLater(Exception):
    """The shared limiter or the circuit breaker says wait. Not a failed attempt."""

    def __init__(self, seconds: int) -> None:
        super().__init__(f"retry in {seconds}s")
        self.seconds = seconds


class BudgetExhausted(Exception):
    """The run has used all of its provider calls."""


class GroundedBudgetExhausted(Exception):
    """The run used all of its grounded searches (the paid ones). Plain calls and page reads can still go on, so a handler
    should catch this and carry on without the search."""


class ProviderFailed(Exception):
    """The provider answered with a failure outcome (rate limit, outage, error). The attempt counts."""

    def __init__(self, outcome: str) -> None:
        super().__init__(outcome)
        self.outcome = outcome


@dataclass(frozen=True)
class StepResult:
    added_evidence: bool = False
    stop_reason: str | None = None  # set to end the whole run after this step (for example 'identity not confirmed')


SEARCH_NUDGE = " Look this up with a web search before answering; do not answer from memory."


class StepContext:
    """What a handler gets: the run's company and the only ways to reach outside: `ask` (a grounded Google search, paid),
    `generate` (a plain model call, tokens only) and `read_page` (a page of a website). Each applies the shared limiter and
    the run's budget, goes through the logged gateway, and feeds the circuit breaker."""

    def __init__(self, run, step, gateway, guard, spend, reader=None) -> None:
        self.run, self.step, self.company_id = run, step, run.company_id
        self._gateway, self._guard, self._spend, self._reader = gateway, guard, spend, reader
        self.queries = 0
        self.pages = 0
        self.model = ""

    def ask(self, prompt: str, *, label: str, research_question=None, fields_asked: int = 0, retry_prompt: str | None = None) -> GroundedAnswer:
        """A grounded search. `label` names the prompt in the cost report (a fixed word such as 'identity.extract', never
        company data). Raises `GroundedBudgetExhausted` when the run's searches are used.

        The model decides by itself whether to search, and on a small brand it often answers from memory without searching (measured
        2026-11-24: the long wording searched 2 times in 6, a short plain question 6 in 6). When no search ran, the question is asked again with up
        to three other wordings (`<label>.retry` when `retry_prompt` is given, `.nudge`, `.nudge2`) until one searches. A later attempt never
        fails the step: if it cannot run (budget, limiter, provider trouble) or none searches, the first answer is returned."""
        answer = self._ask_once(prompt, label, research_question, fields_asked)
        if answer.search_queries:  # (a failed first call has already raised in `_finish`)
            return answer
        # Escalation (owner, 2026-11-27: research must use search, not the model's memory). Each later wording keeps the question
        # first (the shape that searched in the 2026-11-24 measurements) and only differs in how the question is put; an attempt that
        # did not search costs about $0.0001, so trying again is cheap. The first wording that makes the model search wins.
        wordings = []
        if retry_prompt is not None:
            wordings.append((retry_prompt, f"{label}.retry"))
        wordings.append(((retry_prompt or prompt) + SEARCH_NUDGE, f"{label}.nudge"))
        if retry_prompt is not None:
            wordings.append((prompt + SEARCH_NUDGE, f"{label}.nudge2"))
        for wording, name in wordings:
            try:
                later = self._ask_once(wording, name[:60], research_question, fields_asked)
            except (GroundedBudgetExhausted, BudgetExhausted, RetryLater, ProviderFailed):
                return answer  # a later attempt never fails the step
            if later.search_queries:
                return later
        return answer

    def _ask_once(self, prompt: str, label: str, research_question, fields_asked: int) -> GroundedAnswer:
        self._admit(grounded=True)
        answer = self._gateway.ask(prompt, research_question=research_question, fields_asked=fields_asked,
                                   run=self.run, step=self.step, label=label)
        return self._finish(answer)

    def generate(self, prompt: str, *, label: str, research_question=None, fields_asked: int = 0, max_output_tokens: int | None = None) -> TextAnswer:
        """A plain call (no search). Its answer is only a claim by the model; the caller checks it against what was read."""
        self._admit(grounded=False)
        answer = self._gateway.ask_text(prompt, research_question=research_question, fields_asked=fields_asked,
                                        run=self.run, step=self.step, label=label, max_output_tokens=max_output_tokens)
        return self._finish(answer)

    def read_page(self, url: str, *, label: str = "website.page", allow_pdf: bool = False):
        """A page of a website, read through the safe reader. A page already read in this run comes from the cache (no visit).
        `allow_pdf` also accepts a PDF document (read as text)."""
        from tradepilot_apps.research.providers import page_cache
        from tradepilot_apps.research.providers.website import FetchRefused, PageResult, WebsiteReader

        if not source_allowed(self.run, ProviderCode.WEBSITE_FETCH):  # the person left the website reader out of this run
            return PageResult(refusal=FetchRefused("SOURCE_OFF", QueryOutcome.RESTRICTED))
        self.pages += 1
        cached = page_cache.get(self.run.run_id, url, allow_pdf)
        if cached is not None:
            return cached
        self._reader = self._reader or WebsiteReader()
        result = self._reader.read(url, run=self.run, step=self.step, label=label, allow_pdf=allow_pdf)
        page_cache.put(self.run.run_id, url, result, allow_pdf)
        return result

    def resolve_citation(self, url: str, *, label: str = "grounding.resolve") -> str | None:
        """The real address behind a Google citation link, or None when the setting is off or it could not be read."""
        from tradepilot.config import configurations
        from tradepilot_apps.research.providers.website import WebsiteReader

        if not configurations.resolve_grounding_links or not source_allowed(self.run, ProviderCode.WEBSITE_FETCH):
            return None
        self._reader = self._reader or WebsiteReader()
        return self._reader.resolve(url, run=self.run, step=self.step, label=label)

    def _admit(self, grounded: bool) -> None:
        wait = self._guard.seconds_to_wait()
        if wait:
            raise RetryLater(wait)
        spent = self._spend(grounded)
        if spent == "TOTAL":
            raise BudgetExhausted()
        if spent == "GROUNDED":
            raise GroundedBudgetExhausted()
        self.queries += 1

    def _finish(self, answer):
        self.model = answer.model or self.model
        self._guard.record(answer.outcome)
        if answer.outcome in (QueryOutcome.RATE_LIMITED, QueryOutcome.UNAVAILABLE, QueryOutcome.ERROR):
            raise ProviderFailed(answer.outcome)
        return answer


class StepHandler(ABC):
    """The work of one agent. R3 onward adds one per agent; none exists yet, so a real run has no steps."""

    agent_type: str = ""

    @abstractmethod
    def run(self, context: StepContext) -> StepResult: ...


# The order agents run in (identity first). Only agents that have a registered handler get a step.
AGENT_ORDER = [
    AgentType.IDENTITY, AgentType.COMPANY, AgentType.BUSINESS_MODEL, AgentType.PRODUCT, AgentType.RETAIL_CHANNEL,
    AgentType.TRADE, AgentType.SOURCING, AgentType.PEOPLE, AgentType.TRADE_FAIR, AgentType.NEWS_TRIGGER,
    AgentType.COMPETITION, AgentType.TANSHU_FIT, AgentType.RELATIONSHIP, AgentType.EVIDENCE, AgentType.SALES_STRATEGY,
]

HANDLERS: dict[str, StepHandler] = {}


def register(handler: StepHandler) -> None:
    HANDLERS[handler.agent_type] = handler


def planned_agents(questions: list[str] | None = None, sources: list[str] | None = None) -> list[str]:
    """The steps a run plans. With no criteria: every registered step. With criteria: identity (always), the steps the chosen
    questions need, and the provider-data step when that source is ticked."""
    if questions is None and sources is None:
        return [agent for agent in AGENT_ORDER if agent in HANDLERS]
    from tradepilot_apps.research.models import QUESTIONS

    wanted = {AgentType.IDENTITY}
    for key in questions or []:
        wanted.update(QUESTIONS[key][1])
    if ProviderCode.APOLLO in (sources or []):
        wanted.add(AgentType.EVIDENCE)
    return [agent for agent in AGENT_ORDER if agent in wanted and agent in HANDLERS]


def source_allowed(run, source: str) -> bool:
    """False only when the run carries criteria that leave this source out. A run without criteria (or no run) allows all."""
    sources = getattr(run, "criteria_sources", None)
    return not isinstance(sources, (list, tuple)) or source in sources
