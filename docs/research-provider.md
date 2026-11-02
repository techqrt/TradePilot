# Research provider: Gemini

Written for: the owner and the developers who build and run the research workflow (Phase E).

Slice R1 (2026-11-02). It adds the connection to Gemini and nothing else: no research runs, no queue, no trigger from `company/create`. Those are R2 and later.

## 1. Model decision

**Default choice: `gemini-2.5-flash-lite`.** It is set by `GEMINI_MODEL`, with no code change to switch.

Figures below were read from Google's pricing, deprecations and rate-limit pages on 2026-11-02 (through a page summariser, so confirm them in Google AI Studio and your billing console before relying on a budget). Prices are per 1 million tokens on the paid tier.

| Model | Input / output | Google Search grounding (paid) | Shutdown |
|---|---|---|---|
| `gemini-2.5-flash-lite` | $0.10 / $0.40 | 1,500 grounded requests a day free, then $35 per 1,000 | none announced |
| `gemini-3.5-flash-lite` | $0.30 / $2.50 | 5,000 a month free (shared by Gemini 3 and newer), then $14 per 1,000 | none announced |
| `gemini-3.1-flash-lite` | $0.25 / $1.50 | same as 3.5 | **7 May 2027** (rejected for that reason) |

Why `gemini-2.5-flash-lite`:

- Research is dominated by the cost of grounded search, not tokens. A first pass is about 20 grounded calls per company.
- Under about 1,500 grounded calls a day, 2.5 Flash-Lite grounding is free and its tokens are the cheapest listed. A rough call of 3,000 tokens in and 1,000 out costs about $0.0007.
- Above roughly 3,500 to 4,000 grounded calls a day, `gemini-3.5-flash-lite` becomes cheaper because its grounding price is lower. At 100 researches a day (about 2,000 calls) the 2.5 model is cheaper. Revisit if volume grows past that.
- It is the lowest tier, so answers are the least capable. R3 onward judges quality on real companies; if identity resolution is poor, step up to a larger model by changing `GEMINI_MODEL` only.

Paid tier only. On the free tier Google may use prompts to improve its products; on the paid tier it does not (current terms: Google's pricing page, "Used to improve our products" column). Do not run real customer research on a free-tier key.

## 2. Limits to plan around

- Rate limits (requests per minute, tokens per minute, requests per day) apply **per Google Cloud project, not per key**. They depend on the usage tier (Free, Tier 1 after billing is linked, Tier 2 after $100 paid, Tier 3 after $1,000 paid). The exact numbers per model are shown only inside Google AI Studio's rate-limit page for your project, so **read them there and put them here before R2 sets the shared limiter**.
- Requests per day reset at midnight Pacific time.
- A 429 from Google is mapped to the outcome `RATE_LIMITED` and logged; R2 owns the backoff and the shared limiter.

## 3. What R1 built

| Part | File | What it does |
|---|---|---|
| Settings | `tradepilot/config.py`, `.env.example` | `GEMINI_API_KEY` (masked secret), `GEMINI_MODEL` (no default), `GEMINI_TIMEOUT_SECONDS` (5 to 300, default 60). Research is off until key and model are set. |
| Interface | `research/providers/base.py` | `ResearchProvider.search(prompt)` returns a `GroundedAnswer` (outcome, text, cited pages, search queries, token counts). Provider problems come back as the outcome, never as an exception. An answer is `usable` only if it is `FOUND` with text and at least one cited page. |
| Gemini | `research/providers/gemini.py` | `generate_content` with the Google Search tool. Maps 429 to `RATE_LIMITED`, 5xx, timeouts and network errors to `UNAVAILABLE`, other API errors (including a bad key) to `ERROR`, a blocked prompt to `UNAVAILABLE`, text without a cited page to `NO_MATCH`. Structured-output mode is not combined with the search tool (older models refuse the pairing); the prompt asks for JSON and our own code validates it (R3). |
| Fake | `research/providers/fake.py` | For tests and runs without a key. |
| Gateway | `research/providers/gateway.py` | Refuses to call unless a key and model are set **and** an ADMIN enabled the `LLM_WEB_SEARCH` provider in the admin site. Times the call and writes one `ProviderCallLog` row: model, duration, outcome, status code, and sizes only. Never the prompt, the answer, a key or company data; the server log line is equally bare. |
| Public facts | `research/providers/public_facts.py` | The only company data allowed into a prompt: name, aliases, domain, country. Contacts, notes, actions, sales fields and user data are never sent (a test builds a company with all of them). |
| Probe | `manage.py check_research_provider` | One public question ("official domain of Google LLC") to prove the key and model work; on a grounded answer it marks the provider `access_verified`. It never enables the provider. |

Decisions confirmed while building:

- Research may write claims against the **draft** dictionary. The write guard only refuses sales-owned, derived, system and deprecated fields, so no change was needed; a test pins this (`ResearchMayWriteAgainstTheDraftDictionaryTests`).
- AI is not a source type. A claim's `source_type` is the category of the cited page; the claim records `is_ai_generated` and `extracted_by = gemini:<model>`.

## 4. Not verified

- **No real Gemini call has been made**: there is no key in this environment. The SDK calls and the response shape are covered by tests with a stand-in client. First real run: put `GEMINI_API_KEY` and `GEMINI_MODEL` in your local `.env`, then run `python manage.py check_research_provider`. If it fails, send me the one-line output (it contains no key).
- **Citation links.** Google normally returns a redirect link (a `vertexaisearch` URL) for each grounding source with the site's domain as the title. R1 keeps both. Whether the redirect should be resolved to the real page URL before it is stored as a `Source` is decided in R3 after the first real answer is seen.
- Current prices and limits (section 1 and 2) were read from Google's pages through a summariser and are dated 2026-11-02.
