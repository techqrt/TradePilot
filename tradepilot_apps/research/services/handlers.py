from abc import ABC, abstractmethod
from dataclasses import dataclass

from tradepilot_apps.common.models import AgentType, QueryOutcome
from tradepilot_apps.research.providers.base import GroundedAnswer


class RetryLater(Exception):
    """The shared limiter or the circuit breaker says wait. Not a failed attempt."""

    def __init__(self, seconds: int) -> None:
        super().__init__(f"retry in {seconds}s")
        self.seconds = seconds


class BudgetExhausted(Exception):
    """The run has used all of its provider calls."""


class ProviderFailed(Exception):
    """The provider answered with a failure outcome (rate limit, outage, error). The attempt counts."""

    def __init__(self, outcome: str) -> None:
        super().__init__(outcome)
        self.outcome = outcome


@dataclass(frozen=True)
class StepResult:
    added_evidence: bool = False
    stop_reason: str | None = None  # set to end the whole run after this step (for example 'identity not confirmed')


class StepContext:
    """What a handler gets: the run's company and one method, `ask`, that is the only way to reach the provider. `ask`
    applies the shared limiter and the run's budget, makes the call through the gateway, and feeds the circuit breaker."""

    def __init__(self, run, step, gateway, guard, spend) -> None:
        self.run, self.step, self.company_id = run, step, run.company_id
        self._gateway, self._guard, self._spend = gateway, guard, spend
        self.queries = 0

    def ask(self, prompt: str, *, research_question=None, fields_asked: int = 0) -> GroundedAnswer:
        wait = self._guard.seconds_to_wait()
        if wait:
            raise RetryLater(wait)
        if not self._spend():
            raise BudgetExhausted()
        self.queries += 1
        answer = self._gateway.ask(prompt, research_question=research_question, fields_asked=fields_asked)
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


def planned_agents() -> list[str]:
    return [agent for agent in AGENT_ORDER if agent in HANDLERS]
