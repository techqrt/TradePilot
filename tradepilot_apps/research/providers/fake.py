from collections.abc import Callable

from tradepilot_apps.common.models import QueryOutcome
from tradepilot_apps.research.providers.base import Citation, GroundedAnswer, ResearchProvider, Support, TextAnswer


class FakeProvider(ResearchProvider):
    """For tests and local runs without a key or a network. Answers come from a list, in order (the last one repeats),
    or from a function of the prompt. Every prompt it was asked is kept so a test can check what would have been sent."""

    name = "fake"
    model = "fake-model"

    def __init__(
        self, answers: list[GroundedAnswer] | None = None, respond: Callable[[str], GroundedAnswer] | None = None,
        texts: list[TextAnswer] | None = None, respond_text: Callable[[str], TextAnswer] | None = None,
    ) -> None:
        self._answers = list(answers or [])
        self._respond = respond
        self._texts = list(texts or [])
        self._respond_text = respond_text
        self.prompts: list[str] = []  # prompts of grounded searches
        self.text_prompts: list[str] = []  # prompts of plain calls
        self.text_limits: list[int | None] = []  # the output limit each plain call asked for

    def generate(self, prompt: str, max_output_tokens: int | None = None) -> TextAnswer:
        self.text_prompts.append(prompt)
        self.text_limits.append(max_output_tokens)
        if self._respond_text is not None:
            return self._respond_text(prompt)
        if not self._texts:
            return TextAnswer(outcome=QueryOutcome.NO_MATCH, model=self.model)
        return self._texts.pop(0) if len(self._texts) > 1 else self._texts[0]

    def search(self, prompt: str) -> GroundedAnswer:
        self.prompts.append(prompt)
        if self._respond is not None:
            return self._respond(prompt)
        if not self._answers:
            return GroundedAnswer(outcome=QueryOutcome.NO_MATCH, model=self.model)
        return self._answers.pop(0) if len(self._answers) > 1 else self._answers[0]


def found(text: str, *pages: tuple[str, str], model: str = FakeProvider.model, supports: tuple[tuple[str, tuple[int, ...]], ...] = ()) -> GroundedAnswer:
    """A grounded answer with the given (url, title) pages and, optionally, (text, page numbers) supports."""
    return GroundedAnswer(
        outcome=QueryOutcome.FOUND, text=text, citations=tuple(Citation(url, title) for url, title in pages), model=model,
        search_queries=("example query",), supports=tuple(Support(piece, indexes) for piece, indexes in supports),
        tokens_in=100, tokens_out=50,
    )


def text(body: str, model: str = FakeProvider.model) -> TextAnswer:
    """A plain-call answer holding `body` (usually JSON)."""
    return TextAnswer(outcome=QueryOutcome.FOUND, text=body, model=model, tokens_in=1000, tokens_out=100)
