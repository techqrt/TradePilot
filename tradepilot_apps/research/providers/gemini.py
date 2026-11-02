import logging

import httpx
from google import genai
from google.genai import errors, types

from tradepilot_apps.common.models import QueryOutcome
from tradepilot_apps.research.providers.base import Citation, GroundedAnswer, ResearchProvider

logger = logging.getLogger(__name__)


class GeminiProvider(ResearchProvider):
    """Gemini with Grounding with Google Search. The answer is plain text (the prompt asks for JSON and our own code
    validates it): the structured-output setting is not combined with the search tool, because older models refuse that
    pairing. Only pages Gemini reports as grounding sources count as citations."""

    name = "gemini"

    def __init__(self, api_key: str, model: str, timeout_seconds: int = 60, client: genai.Client | None = None) -> None:
        self.model = model
        self._client = client or genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=timeout_seconds * 1000))
        self._config = types.GenerateContentConfig(tools=[types.Tool(google_search=types.GoogleSearch())], temperature=0.0)

    def search(self, prompt: str) -> GroundedAnswer:
        try:
            response = self._client.models.generate_content(model=self.model, contents=prompt, config=self._config)
        except errors.APIError as error:
            return self._failure(self._outcome_for_status(error.code), error.code, f"api error {error.code}")
        except (httpx.TimeoutException, httpx.TransportError) as error:
            return self._failure(QueryOutcome.UNAVAILABLE, None, type(error).__name__)
        return self._read(response)

    @staticmethod
    def _outcome_for_status(code: int | None) -> str:
        if code == 429:
            return QueryOutcome.RATE_LIMITED
        if code is not None and 500 <= code <= 599:
            return QueryOutcome.UNAVAILABLE
        if code in (401, 403):
            return QueryOutcome.ERROR  # a bad key or no permission is our configuration problem, not a finding
        return QueryOutcome.ERROR

    def _failure(self, outcome: str, status_code: int | None, detail: str) -> GroundedAnswer:
        return GroundedAnswer(outcome=outcome, model=self.model, status_code=status_code, detail=detail)

    def _read(self, response) -> GroundedAnswer:
        usage = getattr(response, "usage_metadata", None)
        tokens = {"tokens_in": getattr(usage, "prompt_token_count", None), "tokens_out": getattr(usage, "candidates_token_count", None)}
        feedback = getattr(response, "prompt_feedback", None)
        if getattr(feedback, "block_reason", None):
            return GroundedAnswer(outcome=QueryOutcome.UNAVAILABLE, model=self.model, detail="blocked by the provider", **tokens)
        candidates = getattr(response, "candidates", None) or []
        if not candidates:
            return GroundedAnswer(outcome=QueryOutcome.NO_MATCH, model=self.model, detail="no candidate", **tokens)
        candidate = candidates[0]
        text = "".join(part.text or "" for part in getattr(getattr(candidate, "content", None), "parts", None) or [] if getattr(part, "text", None))
        metadata = getattr(candidate, "grounding_metadata", None)
        citations = self._citations(metadata)
        queries = tuple(getattr(metadata, "web_search_queries", None) or ())
        if not text.strip() or not citations:
            # Text with no cited page is an ungrounded claim: it can never become evidence, so it is not FOUND.
            return GroundedAnswer(
                outcome=QueryOutcome.NO_MATCH, model=self.model, search_queries=queries,
                detail="no text" if not text.strip() else "answer has no cited page", **tokens,
            )
        return GroundedAnswer(outcome=QueryOutcome.FOUND, text=text, citations=citations, search_queries=queries, model=self.model, **tokens)

    @staticmethod
    def _citations(metadata) -> tuple[Citation, ...]:
        seen: dict[str, Citation] = {}
        for chunk in getattr(metadata, "grounding_chunks", None) or []:
            web = getattr(chunk, "web", None)
            url = getattr(web, "uri", None)
            if url and url not in seen:
                seen[url] = Citation(url=url, title=getattr(web, "title", "") or "")
        return tuple(seen.values())
