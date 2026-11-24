from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from tradepilot_apps.common.models import QueryOutcome


@dataclass(frozen=True)
class Citation:
    """One web page the answer is grounded on. Gemini hands back a redirect link and the site's domain as the title."""

    url: str
    title: str = ""

    @property
    def domain(self) -> str:
        """The site the page belongs to: the title when it looks like a domain, else the host of the link."""
        title = self.title.strip().lower()
        if "." in title and " " not in title:
            return title.removeprefix("www.")
        return (urlsplit(self.url).hostname or "").lower().removeprefix("www.")


@dataclass(frozen=True)
class Support:
    """A piece of the answer text and the cited pages Google says back it (indexes into `GroundedAnswer.citations`)."""

    text: str
    citations: tuple[int, ...]


@dataclass(frozen=True)
class GroundedAnswer:
    """What one provider call returned. A failure is data (`outcome`), never an exception and never a guess."""

    outcome: str
    text: str = ""
    citations: tuple[Citation, ...] = ()
    search_queries: tuple[str, ...] = ()
    supports: tuple[Support, ...] = ()
    model: str = ""
    status_code: int | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    detail: str = field(default="", repr=False)  # a short reason for logs; never the prompt or the answer

    @property
    def usable(self) -> bool:
        """Only an answer with text AND at least one cited page can become evidence."""
        return self.outcome == QueryOutcome.FOUND and bool(self.text.strip()) and bool(self.citations)


@dataclass(frozen=True)
class TextAnswer:
    """What a plain model call (no web search) returned. Cheap: only tokens are paid for. It is never evidence by itself:
    whatever it says is checked by our own code against the pages we fetched."""

    outcome: str
    text: str = ""
    model: str = ""
    status_code: int | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    detail: str = field(default="", repr=False)

    @property
    def usable(self) -> bool:
        return self.outcome == QueryOutcome.FOUND and bool(self.text.strip())


class ResearchProvider(ABC):
    """A web-research backend. One call asks one question and returns text plus the pages it relied on."""

    name: str = ""
    model: str = ""

    @abstractmethod
    def search(self, prompt: str) -> GroundedAnswer:
        """Never raises for provider-side problems (rate limit, timeout, block): those come back as the outcome."""

    @abstractmethod
    def generate(self, prompt: str, max_output_tokens: int | None = None) -> TextAnswer:
        """A plain call with JSON output and no search tool. Same rule: failures come back as the outcome."""
