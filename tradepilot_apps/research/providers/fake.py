from collections.abc import Callable

from tradepilot_apps.common.models import QueryOutcome
from tradepilot_apps.research.providers.base import Citation, GroundedAnswer, ResearchProvider


class FakeProvider(ResearchProvider):
    """For tests and local runs without a key or a network. Answers come from a list, in order (the last one repeats),
    or from a function of the prompt. Every prompt it was asked is kept so a test can check what would have been sent."""

    name = "fake"
    model = "fake-model"

    def __init__(self, answers: list[GroundedAnswer] | None = None, respond: Callable[[str], GroundedAnswer] | None = None) -> None:
        self._answers = list(answers or [])
        self._respond = respond
        self.prompts: list[str] = []

    def search(self, prompt: str) -> GroundedAnswer:
        self.prompts.append(prompt)
        if self._respond is not None:
            return self._respond(prompt)
        if not self._answers:
            return GroundedAnswer(outcome=QueryOutcome.NO_MATCH, model=self.model)
        return self._answers.pop(0) if len(self._answers) > 1 else self._answers[0]


def found(text: str, *pages: tuple[str, str], model: str = FakeProvider.model) -> GroundedAnswer:
    """A grounded answer with the given (url, title) pages."""
    return GroundedAnswer(
        outcome=QueryOutcome.FOUND, text=text, citations=tuple(Citation(url, title) for url, title in pages), model=model,
        search_queries=("example query",), tokens_in=100, tokens_out=50,
    )
