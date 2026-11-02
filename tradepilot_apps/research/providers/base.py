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
class GroundedAnswer:
    """What one provider call returned. A failure is data (`outcome`), never an exception and never a guess."""

    outcome: str
    text: str = ""
    citations: tuple[Citation, ...] = ()
    search_queries: tuple[str, ...] = ()
    model: str = ""
    status_code: int | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    detail: str = field(default="", repr=False)  # a short reason for logs; never the prompt or the answer

    @property
    def usable(self) -> bool:
        """Only an answer with text AND at least one cited page can become evidence."""
        return self.outcome == QueryOutcome.FOUND and bool(self.text.strip()) and bool(self.citations)


class ResearchProvider(ABC):
    """A web-research backend. One call asks one question and returns text plus the pages it relied on."""

    name: str = ""
    model: str = ""

    @abstractmethod
    def search(self, prompt: str) -> GroundedAnswer:
        """Never raises for provider-side problems (rate limit, timeout, block): those come back as the outcome."""
