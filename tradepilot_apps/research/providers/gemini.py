import logging

import httpx
from google import genai
from google.genai import errors, types

from tradepilot_apps.common.models import QueryOutcome
from tradepilot_apps.research.providers.base import Citation, GroundedAnswer, ResearchProvider, Support, TextAnswer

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
        # Plain extraction: no search tool, so JSON output mode is allowed here.
        self._text_config = types.GenerateContentConfig(temperature=0.0, response_mime_type="application/json", max_output_tokens=2048)

    def search(self, prompt: str) -> GroundedAnswer:
        try:
            response = self._client.models.generate_content(model=self.model, contents=prompt, config=self._config)
        except errors.APIError as error:
            return self._failure(self._outcome_for_status(error.code), error.code, f"api error {error.code}")
        except (httpx.TimeoutException, httpx.TransportError) as error:
            return self._failure(QueryOutcome.UNAVAILABLE, None, type(error).__name__)
        return self._read(response)

    def generate(self, prompt: str, max_output_tokens: int | None = None) -> TextAnswer:
        """`max_output_tokens` raises the default limit for an answer that is long by nature (a list of 30 people); a reply cut off
        by the limit is not valid JSON and would be lost whole."""
        config = self._text_config if max_output_tokens is None else types.GenerateContentConfig(
            temperature=0.0, response_mime_type="application/json", max_output_tokens=max_output_tokens)
        try:
            response = self._client.models.generate_content(model=self.model, contents=prompt, config=config)
        except errors.APIError as error:
            return TextAnswer(outcome=self._outcome_for_status(error.code), model=self.model, status_code=error.code, detail=f"api error {error.code}")
        except (httpx.TimeoutException, httpx.TransportError) as error:
            return TextAnswer(outcome=QueryOutcome.UNAVAILABLE, model=self.model, detail=type(error).__name__)
        tokens = self._tokens(response)
        if getattr(getattr(response, "prompt_feedback", None), "block_reason", None):
            return TextAnswer(outcome=QueryOutcome.UNAVAILABLE, model=self.model, detail="blocked by the provider", **tokens)
        candidates = getattr(response, "candidates", None) or []
        parts = getattr(getattr(candidates[0], "content", None), "parts", None) or [] if candidates else []
        text = "".join(part.text or "" for part in parts if getattr(part, "text", None))
        if not text.strip():
            return TextAnswer(outcome=QueryOutcome.NO_MATCH, model=self.model, detail="no text", **tokens)
        return TextAnswer(outcome=QueryOutcome.FOUND, text=text, model=self.model, **tokens)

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
        tokens = self._tokens(response)
        feedback = getattr(response, "prompt_feedback", None)
        if getattr(feedback, "block_reason", None):
            return GroundedAnswer(outcome=QueryOutcome.UNAVAILABLE, model=self.model, detail="blocked by the provider", **tokens)
        candidates = getattr(response, "candidates", None) or []
        if not candidates:
            return GroundedAnswer(outcome=QueryOutcome.NO_MATCH, model=self.model, detail="no candidate", **tokens)
        candidate = candidates[0]
        text = "".join(part.text or "" for part in getattr(getattr(candidate, "content", None), "parts", None) or [] if getattr(part, "text", None))
        metadata = getattr(candidate, "grounding_metadata", None)
        citations, index_map = self._citations(metadata)
        supports = self._supports(metadata, index_map)
        queries = tuple(getattr(metadata, "web_search_queries", None) or ())
        if not text.strip() or not citations:
            # Text with no cited page is an ungrounded claim: it can never become evidence, so it is not FOUND.
            return GroundedAnswer(
                outcome=QueryOutcome.NO_MATCH, model=self.model, search_queries=queries,
                detail="no text" if not text.strip() else "answer has no cited page", **tokens,
            )
        return GroundedAnswer(outcome=QueryOutcome.FOUND, text=text, citations=citations, search_queries=queries, supports=supports, model=self.model, **tokens)

    @staticmethod
    def _tokens(response) -> dict:
        """What Google bills: input = the prompt plus any search results fed back to the model; output = the answer plus the
        model's hidden 'thinking' tokens (billed as output)."""
        usage = getattr(response, "usage_metadata", None)
        prompt, answer = getattr(usage, "prompt_token_count", None), getattr(usage, "candidates_token_count", None)
        if prompt is None and answer is None:
            return {"tokens_in": None, "tokens_out": None}
        return {
            "tokens_in": (prompt or 0) + (getattr(usage, "tool_use_prompt_token_count", None) or 0),
            "tokens_out": (answer or 0) + (getattr(usage, "thoughts_token_count", None) or 0),
        }

    @staticmethod
    def _citations(metadata) -> tuple[tuple[Citation, ...], dict[int, int]]:
        """The cited pages without repeats, and where each of Google's own chunk numbers went (so a support can find its page)."""
        seen: dict[str, int] = {}
        found: list[Citation] = []
        index_map: dict[int, int] = {}
        for number, chunk in enumerate(getattr(metadata, "grounding_chunks", None) or []):
            web = getattr(chunk, "web", None)
            url = getattr(web, "uri", None)
            if not url:
                continue
            if url not in seen:
                seen[url] = len(found)
                found.append(Citation(url=url, title=getattr(web, "title", "") or ""))
            index_map[number] = seen[url]
        return tuple(found), index_map

    @staticmethod
    def _supports(metadata, index_map: dict[int, int]) -> tuple[Support, ...]:
        found = []
        for support in getattr(metadata, "grounding_supports", None) or []:
            text = getattr(getattr(support, "segment", None), "text", None) or ""
            indexes = sorted({index_map[number] for number in (getattr(support, "grounding_chunk_indices", None) or []) if number in index_map})
            if text.strip() and indexes:
                found.append(Support(text=text.strip(), citations=tuple(indexes)))
        return tuple(found)
