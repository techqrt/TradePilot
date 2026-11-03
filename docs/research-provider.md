# Research provider: Gemini

Written for: the owner and the developers who build and run the research workflow (Phase E).

Slice R1 (2026-11-02). It adds the connection to Gemini and nothing else: no research runs, no queue, no trigger from `company/create`. Those are R2 and later.

## 1. Model decision

**Default choice: `gemini-3.5-flash-lite`** (changed on 2026-11-02 after the first real call). It is set by `GEMINI_MODEL`, with no code change to switch.

What happened: the first choice, `gemini-2.5-flash-lite`, was the cheapest on paper, but Google answers a real call with 404 "no longer available to new users" and points to `gemini-3.5-flash-lite`. The model list for the owner's key (46 models that accept `generateContent`) confirms 3.5 Flash-Lite is available. A plain call on it works, so the key is valid.

Prices below were read from Google's pricing and deprecations pages on 2026-11-02 (through a page summariser, so confirm them in Google AI Studio and your billing console before relying on a budget). Per 1 million tokens, paid tier.

| Model | Input / output | Google Search grounding (paid) | Status |
|---|---|---|---|
| `gemini-3.5-flash-lite` | $0.30 / $2.50 | 5,000 a month free (shared by Gemini 3 and newer), then $14 per 1,000 | **chosen**, no shutdown announced |
| `gemini-3.1-flash-lite` | $0.25 / $1.50 | same | shutdown **7 May 2027**, rejected |
| `gemini-2.5-flash-lite` | $0.10 / $0.40 | 1,500 a day free, then $35 per 1,000 | **404 for this key** (closed to new users) |

What it costs, and what to change (2026-11-03). The earlier figure of about $1,000 a month assumed 100 companies a day with 20 grounded searches each. That design is too expensive and is dropped. Measured on the owner's key: an extraction call over a page of text costs about **$0.0006** in tokens (1,196 tokens in, 84 out on `gemini-3.5-flash-lite`), so tokens are almost free. The price is the grounded search, **$14 per 1,000 searches** after the first 5,000 a month. Therefore **the model is not the lever; the number of grounded searches is.** The other cheap models give almost nothing: `gemini-3.1-flash-lite` saves about $0.0001 a call and shuts down on 7 May 2027; `gemma-4-26b-a4b-it` answered a plain call but missed one of two countries and has no search tool, so it stays an option for plain extraction only, after a quality test.

The cheaper design (Phase E, from R3):

1. **Read the company's own website first** (a plain page fetch, free), and have the model extract fields from that text. This covers most of identity, company profile, products and contacts, and the cited URL is the real page (no redirect link).
2. **Use grounded search only for what a website cannot say** (retail partners, news, trade data, registry): at most `MAX_GROUNDED_CALLS_PER_RUN` (default 4) per company.

Estimate per company, with 5 plain calls (about $0.003 each) and 4 grounded searches (about $0.014 each, more if one prompt runs several searches): **about $0.08 to $0.14**, nothing at all for the grounded part while inside the free 5,000 searches a month (about 1,250 companies a month at 4 each). Rough monthly cost: 10 companies a day is about $8 (tokens only); 100 companies a day is about $180. These are estimates; the call log keeps the counts so the first real runs give the true figure.

**Right now grounded search is blocked on the owner's key** (429 on both `gemini-3.5-flash-lite` and `gemini-3.1-flash-lite`, retested 2026-11-03) while plain calls work, so the project has no grounding quota (free tier or no billing linked). The website-first design can be built and tested before that is fixed. The free tier may use prompts for product improvement, so test it only with public company data, never with customer data, until the key is on the paid tier.

If answers are poor in R3, step up to a larger model by changing `GEMINI_MODEL` only.

Paid tier only. On the free tier Google may use prompts to improve its products; on the paid tier it does not (Google's pricing page, "Used to improve our products" column). Do not run real customer research on a free-tier key.

**Open blocker found on 2026-11-02:** with grounding switched on, `gemini-3.5-flash-lite` returns 429 `RESOURCE_EXHAUSTED` ("exceeded your current quota") on the owner's key, while the same call without grounding succeeds. The pricing page says Google Search grounding is not available on the free tier for these models, so the project behind this key is probably on the free tier or has no billing account linked. Until grounded calls work, `check_research_provider` fails with `RATE_LIMITED` and nothing can be researched for real. Fix on Google's side: link a billing account to the project in Google AI Studio (Tier 1), then run the probe again.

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
