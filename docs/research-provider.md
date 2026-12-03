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

## 6. R3: reading the website and the identity step (2026-11-03)

R3 is for testing. It does not switch on research when a company is created (`RESEARCH_AUTO_ON_CREATE` is off by default). Run one company on demand:

```
python manage.py load_field_dictionary tradepilot_apps/dictionary/data/field_dictionary_draft.csv   # once
python manage.py research_company <company_id>
```

It needs `GEMINI_API_KEY` and `GEMINI_MODEL`. It does not need the queue, a worker, Redis, or the ADMIN "enabled" switch; the daily run caps still apply. It prints the run, the steps, the calls used, what was found (with the page and the quote for each fact), the open gaps, and an estimated cost.

What the identity step does, in order:

1. If the company has a domain, read its home page (https, then http if the site is down) and up to two more pages that look useful (about, contact, products, stores). If it has no domain, ask the model for at most three domains it is confident about, ignore any that do not look like the company name, and accept one only if a page on it mentions the name.
2. One plain model call extracts the company name and the head-office country. **Every fact must come with a quote that really appears on the page it names, or it is dropped.** Page text is given to the model as untrusted data.
3. The identity confidence is computed by our code from fixed points (name in the page title or headings 30, name in the text 10, a person-given domain that matches 25, a domain that looks like the name 15, the model agrees 10, country matches 10). **One website alone is capped at 85, below the 95 that means "confirmed"**, so the run stops after identity and records a gap until a second independent source or a person confirms. These points are a proposal for the owner to confirm (sign-off S-3). A weaker result never lowers an existing confidence.
4. Evidence is written through the normal evidence service: source type `OFFICIAL_COMPANY`, the fetched page as the source (public source, content hash, retrieval time), status `UNVERIFIED`, flagged as AI-generated with `extracted_by = gemini:<model>`. Fields: `identity.website_domain`, `identity.company_name`, `company.country`. The company's own columns (name, domain, country, kind) are never changed; only `identity_confidence` is set, by the system. Whether it is a company, a brand or both is always left as a gap for a person.
5. Gaps are kept one per company, field and reason; a later run that answers a gap closes it and links the claim that answered it.

The website reader (`research/providers/website.py`) is a security boundary because the domain is typed by a person or named by a model: http and https on ports 80 and 443 only; no user name or password in the address; every address the name resolves to must be public (loopback, private, link-local, cloud-metadata, multicast and reserved ranges are refused) and the connection goes to that checked address, so the name cannot be re-pointed after the check; the same checks on each of at most 3 redirects; robots.txt is read and obeyed; no cookies, no proxy from the environment, a size limit (1 MB), a time limit (10 s) and text pages only. Each page read is logged by outcome and size, never by address or text, and the HTTP libraries are kept from logging addresses.

Real runs on 2026-11-03 (plain calls only, the grounded search is still blocked on the key):

| Company | Domain | Result | Calls | Tokens | Estimated cost |
|---|---|---|---|---|---|
| Park Life Designs | not given; the model named `parklifedesigns.com`, the site mentioned the name | confidence 55; domain and name claims | 2 model calls, 3 pages | 2,920 in / 72 out | about $0.001 |
| Patagonia | `patagonia.com` given | confidence 65; domain and name claims | 1 model call, 3 pages | 2,100 in / 72 out | about $0.0008 |

The head-office country was not stated on the home pages read, so it stayed a gap; the next steps (R4) can look at contact pages. The cost of the identity step is a fraction of a cent. Free tier note: these runs used a key that appears to be on the free tier, so only public companies were used.

## 7. Cost of every prompt (2026-11-03)

Every model call and every page read is logged in `provider_call_log` with the run and step it belongs to, a fixed **prompt label** (for example `identity.find_domain`, `identity.extract_facts`; a label names the prompt, never the company), the input and output tokens, the number of grounded searches, and the estimated cost in micro-dollars (1 dollar = 1,000,000, so sums are exact). Failed calls cost nothing. Page reads are free and are listed so a report shows the whole run.

- **Input tokens** are the prompt plus any search results Google fed back to the model; **output tokens** are the answer plus the model's hidden "thinking" tokens, because Google bills both. (Checked in the SDK's usage fields; the search part is not proven until grounded search works on the key.)
- **A grounded search is charged per search the model actually ran** (a prompt can run several or none), not per prompt.
- **Prices** are built in for `gemini-3.5-flash-lite` and `gemini-3.1-flash-lite` (read from Google's price page on 2026-11-02). For another model, or when Google changes prices or your plan changes, set all three in the environment: `GEMINI_PRICE_INPUT_PER_MILLION`, `GEMINI_PRICE_OUTPUT_PER_MILLION`, `GEMINI_PRICE_PER_THOUSAND_SEARCHES`. A model with no known price is shown as "price unknown" and costs `$0` in the totals with a warning; it is never given an invented price. Setting only some of the three is refused at startup.
- **These are list-price estimates.** They ignore free allowances and discounts. `GEMINI_FREE_SEARCHES_PER_MONTH` (default 5000) is used only by the month-to-date report.

Where to see it:

```
python manage.py research_company <company_id>     # ends with the cost of each prompt of that run
python manage.py research_costs                    # last 7 days: by day, by prompt, by run, and this month's searches vs the free allowance
python manage.py research_costs --days 30
python manage.py research_costs --run <run_id>     # one run's prompts
```

The admin site's "Provider call logs" page lists the same rows with the run, label, tokens and cost.

Real figures (2026-11-03, plain calls only): finding a domain from the model's memory cost about $0.00003 to $0.00004 per call (55 tokens in); the fact-extraction prompt over three web pages cost about **$0.0008** (2,100 tokens in, 68 out). Page reads cost nothing. Neither identity prompt is where the money goes; the grounded searches will be.

Two things the real runs showed, for the next steps:
- The model's memory of a company's domain is not reliable. The same question gave `parklifedesigns.com` in one run and an empty answer in another. A grounded search (needs the plan upgrade) is the dependable way to find a website; it will cost about $0.014 per search beyond the free allowance.
- A site can refuse a repeated visit (one returned HTTP 4xx on a later run). That is recorded as a gap, never retried in a loop. Put a contact address in `WEBSITE_FETCH_USER_AGENT`.

## 8. Grounded search retest after credits were added (2026-11-17)

Credits were added to the Gemini account and grounded search was retested on the owner's key. **It still fails.** Every grounded call returns `429 RESOURCE_EXHAUSTED` ("You exceeded your current quota"), on all eight Flash models that exist for the key (`gemini-3.5-flash-lite`, `3.5-flash`, `3.1-flash-lite`, `3-flash-preview`, `flash-latest`, `flash-lite-latest`, `3.6-flash`, `3.7-flash`, `3.8-flash`); the 2.5 models are closed to new users (404). Plain calls on the same key and models work. Failed calls cost nothing. So the project behind the key still has no Google Search grounding quota, which is how a project on the free tier behaves.

Likely reasons (cannot be checked from here, because it needs the owner's Google account):
- Credits alone may not switch a project to the paid tier. In Google AI Studio, open **API keys** and check the **Plan** shown for the project this key belongs to. If it says "Free tier", use **Set up billing** and link a Cloud Billing account to that project (Tier 1). The credits then apply to that billing account.
- The key may belong to a different project than the one that was funded. Create a key inside the billing-enabled project and put it in `.env`.
- A change from Free to Tier 1 normally takes effect at once, but a later upgrade can take up to 10 minutes.

When the plan shows as paid, rerun `python manage.py check_research_provider`. It passes only if a grounded call returns text with cited pages. Then run a real test (`research_company`, `research_costs`) to confirm what is still unproven: the shape of real grounding data (whether the cited links are redirect links, how many pages come back), the token fields of a grounded response (tool-use and thinking tokens), and that the cost estimate matches Google's usage page.

## 9. Grounded search works: real results (2026-11-17)

The owner's project now has search quota (`check_research_provider` passes). Real calls on `gemini-3.5-flash-lite`:

| Question | Result | Searches | Tokens in / out | Logged cost |
|---|---|---|---|---|
| Official domain of Park Life Designs | `parklifedesigns.com`, cited | 1 | 30 / 13 | $0.014042 |
| Which retailers sell Park Life Designs | Chewy, Wayfair, Walmart, Target, Faire, Everything But The Dog, its own site; cited | 1 to 2 (varied between runs) | 22 / 149 | $0.014379 |

What the real responses showed (this settles the "not verified" items of sections 3 and 7):

- **A search costs about $0.014; tokens are a rounding error** (tens to a few hundred tokens). The logged cost is the list price of the searches the model ran plus tokens, and matches the one-search price. The invoice is still the truth: compare Google's usage page with `research_costs` once.
- **The model may answer without searching.** Asked "what is Patagonia's domain" it answered from memory, with no grounding data. Our provider treats text with no cited page as `NO_MATCH` (never evidence) and nothing is billed for a search that did not run. Wording such as "Search the web and ..." makes it search more often but does not guarantee it.
- **Cited pages come as Google redirect links** (`vertexaisearch.cloud.google.com/grounding-api-redirect/...`) with the real site's domain as the title (`chewy.com`). The domain is reliable and is what the source category is decided from. The link itself is not the page's own address. Storing the redirect as the source address is acceptable for now; resolving it to the real page (a safe fetch that follows the redirect) is a later choice, because it costs a request per citation and the first hop is Google's own server.
- **Token extras.** `tool_use_prompt_token_count` and `thoughts_token_count` were empty for this model and these prompts. The code adds them when present.
- **Search finds the domain reliably** where the model's memory did not (see section 7): both phrasings returned `parklifedesigns.com` with a cited page. Using one search for domain discovery costs about $0.014 per company without a domain, and the first 5,000 searches a month are free according to Google's price page (check the usage page; this is unverified here).
- The month-to-date figure in `research_costs` counts the searches logged in the database it runs against, so check Google's usage page for the true total across all databases and keys.

Suggested next change (not built, waiting for a decision): when a company has no domain, the identity step asks one grounded search for the domain (instead of the model's memory), keeps the cited domain only if it looks like the company name and a page on it mentions the name (the existing checks), and counts the search against `MAX_GROUNDED_CALLS_PER_RUN`.

## 10. R4: company profile and business model steps (2026-11-17)

Three research steps now run in order for a company, each reading only the company's own website (testing only; nothing starts automatically): **IDENTITY** (R3), **COMPANY**, **BUSINESS_MODEL**.

```
python manage.py research_company <company_id> --continue-despite-identity "why you are letting it go on"
```

**Why the flag.** One website alone is capped at 85 identity confidence, below the 95 that counts as confirmed, so without the flag the run stops after the identity step (the handover's stop rule) and the other steps are skipped. With it, a person lets the run continue on a stated reason, which is stored on the run (`identity_override_reason`) and printed in the report. Every claim stays `UNVERIFIED`. The reason may not be blank.

**What each step writes** (all `OFFICIAL_COMPANY` source, `UNVERIFIED`, the page and the quote shown next to the claim):

| Step | Fields | How |
|---|---|---|
| IDENTITY | `identity.website_domain`, `identity.company_name`, `company.country` | R3 |
| COMPANY | `company.corporate_office_address`, `company.city`, `company.state_province`, `company.business_type` | one plain model call over the pages |
| COMPANY | `digital.company_linkedin_page`, `digital.online_store_url` | read from **links on the page**, no model; flagged as not AI-generated (`extracted_by` = "TradePilot website reader") |
| BUSINESS_MODEL | `company.business_model`, `channels.distribution_model`, `brand.private_label_own_brand` | one plain model call; stays below `VERIFIED` because the business model wants three independent source categories and one site is one |

What it does not write: estimated company size and revenue (estimates are not stated on a home page), the status field (its meaning is unclear in the dictionary), the sales-owned fields (never), and the company's own columns (never; only `identity_confidence`, set by the system).

**Checks on what the model says** (all in our code, never trusting the model):
1. The quote must be on the page it names.
2. The answer must be made of the quote's own words (at least half the words; any number such as a year or postcode must match exactly). This caught "sells its own brand" under a quote that only said the company offers pet bowls.
3. A quote must show a cue word for the question (for a location: "head office", "based in", "located", "studio in" and similar; for the brand question: "own brand", "private label"; and so on). This caught a shipping origin ("ships from MA") being taken for the head-office state, and a sentence about what Patagonia makes being taken as an answer to "own brand or private label".
4. The value must pass the dictionary field's own validation.
These checks trade recall for honesty: fewer claims and more gaps, and each gap says why ("The pages read did not say.", "No website of the company is known.", "The website could not be read.").

**The site is visited once per run.** Pages read are kept for an hour per run (in Redis when it is configured), so the second and third steps do not visit the site again. A refusal (robots, a 4xx) is kept for ten minutes so a site that said no is not asked again straight away.

**Finding the site with one search.** When a company has no domain, the identity step asks one grounded search for it. The model sometimes answers without searching (then nothing is billed and the model's memory is asked instead), and the domain is only used if it looks like the company name and a page on it mentions the name.

Real runs, 2026-11-17 (`gemini-3.5-flash-lite`, public companies, throwaway database):

| Company | Claims | Calls | Estimated cost |
|---|---|---|---|
| Park Life Designs, no domain | domain, name, online store link, "wholesale" | 1 search, 3 plain calls, 3 pages | $0.0159 (the search is $0.014) |
| Park Life Designs, search skipped by the model | domain, name, store link | 3 plain calls, memory fallback | $0.0028 |
| Patagonia, domain given | domain, name ("Patagonia, Inc." from the copyright line), business type, shop link | 3 plain calls | $0.0026 |

Without any search a whole company costs about a quarter of a cent; with one search about a cent and a half. Each plain prompt is $0.0005 to $0.001.

Not verified: sites that need JavaScript show little text (the reader sees the raw page), so a company with a thin home page gets mostly gaps; R5 uses grounded search for what a site cannot say (retail partners, news, trade).

## 11. R5: product, retail channel and sourcing steps (2026-11-23)

Three more steps, in this order after the first three: **PRODUCT**, **RETAIL_CHANNEL**, **SOURCING** (testing only; run with `research_company <id> --continue-despite-identity "reason"`).

| Step | Fields | How |
|---|---|---|
| PRODUCT | `product.primary_product_category`, `product.product_categories` | the company's own pages, one plain model call |
| RETAIL_CHANNEL | `channels.key_retail_customers`, `channels.marketplaces` | **one grounded search** |
| SOURCING | `sourcing.sourcing_countries` (ISO codes), `sourcing.current_supplier_type`, `sourcing.certifications_compliance_requirements` | the company's own pages, one plain model call |

**List fields.** A field that holds several values (categories, countries, retailers) gets one claim per item, and the profile shows the union. For a list answer the quote must be on the page, must show a cue word, and every item must be made of the quote's words (so an item the quote does not contain is dropped on its own). Countries are written as ISO codes from a built-in list of common countries (`common/countries.py`); a country name that is not in the list is dropped, never guessed.

**How a retailer becomes evidence.** The search is asked for one short line per retailer ("Chewy: online"). Google ties each line of its answer to the page it cites for that line, and we keep that tie. A retailer is accepted only when the line is tied to a page **of that same retailer** (the cited site's name matches the retailer's name) and that page is not the company's own site. The claim's evidence is the answer line plus the cited page (a Google redirect link, with the retailer's domain as its title). The source is a retailer website (or a B2B directory for Faire and similar), the evidence scope is `ONLINE_LISTING`, and the claim stays `UNVERIFIED`. We did not read the cited page ourselves; the source row says it came from the search provider. Marketplaces (Amazon, Etsy, eBay, Faire and similar) go to `channels.marketplaces`.

**What it will not do.**
- An online listing is never a physical-store claim. Even when the answer says "in stores", nothing is written to `channels.retail_store_presence` or `channels.number_of_stores`; both stay open gaps with the reason "needs verification: store-level evidence".
- It never creates a `CompanyRelationship` (a retail partner is a fact a person records; the claims are the evidence).
- No trade or import data: there is no licensed provider yet, so the TRADE step does not exist.

Real runs, 2026-11-23 (`gemini-3.5-flash-lite`, public companies, throwaway database):

| Company | Retail evidence | Calls | Estimated cost |
|---|---|---|---|
| Park Life Designs, no domain | Target ("online and in stores"), Chewy, Faire (marketplace) | 2 search calls (1 answered without searching), 4 plain calls, 3 pages | $0.0172 |
| Patagonia, domain given | REI, Dick's Sporting Goods, Backcountry | 1 search call that ran 3 searches, 4 plain calls, 3 pages | $0.0466 |

The search is the whole cost and Google decides how many searches one question runs (one to three), so a company costs $0.015 to $0.05. `grounded searches used` in the report counts calls that were allowed to search; the cost counts the searches that really ran. Sourcing came back empty for both companies: a home page rarely says where products are made, so those fields are gaps, which is the honest result. Product categories read from a navigation menu include menu labels such as "Gift Guide" or "Activism"; each is shown with its quote so a person can discard them.

## 12. People step (R6, built 2026-11-23)

Finds the people a company names on its own website with a job title. Testing only, like the other steps; nothing runs on company create.

- It reads the home page and up to two pages whose link looks like a team page (`team`, `leadership`, `people`, `management`, `founders`, `executive`, `board`, `about`...), then makes ONE plain model call (`people.extract_people`, about $0.0008). No search is used.
- A person is kept only if the quote is on the page it names, the quote holds the whole name and a title made of the quote's own words, the name looks like a person (not a heading, a company or a role word), and the quote has no `@`. Testimonial authors and customers are excluded by the prompt. At most 8 people.
- Best buyer (sourcing, buying, procurement, category) fills `people.buying_sourcing_decision_maker` and `..._role`; best leader (founder, CEO, president, managing director) fills `people.executive_decision_maker` and `..._role`; other VP/director-level people go to `people.other_relevant_decision_makers` as "Name, Title". Anyone else (an intern, a marketer) is not stored. All claims are UNVERIFIED with the page and quote.
- **Privacy rules (built in):** only the company's public facts go to the model (never contacts, notes, CRM fields or user names); **no email or phone is ever collected**, even if the page shows one, and `people.decision_maker_public_email/phone` always get a NEEDS_VERIFICATION gap saying a person decides how contact details are gathered; a person already marked `do_not_contact` on the company is neither stored nor suggested (matched ignoring case, spacing and punctuation); the log holds counts only (people, held back, suggestions), never a name or title; a `Contact` row is never created.
- Up to 3 "Add NAME (TITLE) as a contact" suggestions (type `CONTACT_TO_APPROACH`, INFERRED, citing the claims, `generated_by="research:people"`), buyers before leaders, skipping people who are already contacts. They go through `SuggestionIntake`, so the identity gate applies (a run continued on a person's reason carries that reason). A suggestion that fails to store is logged and does not undo the evidence.
- **Open question for the owner:** claims are append-only, so a named person's data cannot be erased from the evidence table on request. If data-protection law applies to the people named, decide before this step is used for real: erasure/redaction rules, retention, and whether names should be stored at all.

Real run, 2026-11-23: Patagonia (domain given): the site names nobody on a reachable team page, so every `people.*` field stayed an open gap with a reason; people step $0.0008, whole run $0.0475 (3 searches). **Not verified on a real page:** a company with a readable team page (Warby Parker refuses the fetch; the 37signals run stopped after two steps without evidence, before this step). The positive path is covered by tests with fake pages only.

## 13. News, competition and Tanshu fit steps (R7, built 2026-11-24)

Three steps, testing only like the others. The order is: ... people, news, competition, Tanshu fit. **The TRADE_FAIR step is not built:** the dictionary has no field to hold a trade-fair claim, so there is nowhere honest to put one. Owner to decide whether to add a field.

- **News (`NEWS_TRIGGER`)**: ONE grounded search (`news.find_events`, about $0.014). A line is kept only if it starts with `Launch:`, `Expansion:` or `New stores:`, contains the company's name (first two words, ignoring spacing and case), has more than the name in it, and Google ties it to a cited page. An exact day (YYYY-MM-DD) is kept only if it is a real day, not in the future and not older than three years; otherwise the date stays empty (never guessed). Each event is a `BusinessEvent` (UNVERIFIED) linked to a claim on `events.recent_product_launches` or `events.recent_expansion` that carries the page and the quote; a page of the company's own site is `OFFICIAL_COMPANY`, any other `NEWS_PRESS`. `is_buying_trigger` is never set: `events.buying_trigger` and `events.evidence_of_buying_trigger` always get a NEEDS_VERIFICATION gap (a person judges triggers). Repeats of the same event are not stored twice.
- **Competition (`COMPETITION`)**: ONE grounded search (`competition.find_competitors`). A brand line is kept only if Google ties it to a cited page that is not the company's own site and it is not the company itself. One claim per brand on `competition.main_competitor_brands`. The pages are general web pages, so the source category is `NEWS_PRESS` (closest fit; owner may want a different category because it counts toward `min_source_categories`). `competition.competitive_situation` always gets a NEEDS_VERIFICATION gap. It never writes a `CompanyRelationship`.
- **Tanshu fit (`TANSHU_FIT`)**: no model, no search, free. Compares the words of the company's product-category claims with each active `TanshuCapability` (category, product name, description); the best three become `TOP_OPPORTUNITY` rows ranked 1 to 3, and categories no capability shares a word with become up to three `WHITE_SPACE` rows. Rows are INFERRED, cite the claims, and say in the rationale that this is a recommendation from shared words and not buyer intent. No score is made. With no capability rows entered (the table starts empty) or no product claims, nothing is stored. Audience and menu words (women, kids, gift, guide, sale...) are ignored. A retried step does not store its rows twice; claims from RESTRICTED sources are not used.

Real runs, 2026-11-24 (Patagonia, throwaway database, one invented capability `Insulated jacket` entered only in that database): news found one launch with its day and cited page ($0.014); both competition searches and the first news search were answered by the model from memory with no search, which counts as NO_MATCH (not evidence, not billed), so competition stayed a gap with the reason "The search returned no cited page". The first Tanshu run turned menu labels ("Women's", "Men's") into white-space rows; fixed (a label with no meaningful word gives no row). **Not verified:** a real competition answer with cited pages; the word-matching quality on real capability lists; the stop rule (two steps in a row with no evidence) skipped these three steps on the first real run because sourcing and people had added nothing: for the second run it was switched off in a throwaway shell only. **Owner decision needed:** that rule makes the search-based steps unreachable for sites that say little. Options: count only steps that spent a paid search, or run cheap and paid steps in separate groups.

## 14. Research API (R8, built 2026-11-24)

Four endpoints under `api/v1/research/run/`: `create` (POST, 201), `get`, `get_all` (GET), `cancel` (PUT). No migration.

- **Create** needs `company_id` and may carry `identity_override_reason` (the same reason `research_company --continue-despite-identity` takes; blank is refused, kept on the run). Order of checks: company exists and is active (404), the person may edit it (403: creator, sales owner, MANAGER, ADMIN, the S9 rule), a run is already active (409), research cannot start now (409, the message says why: no key or model, no queue, no steps, provider not enabled), a daily limit was reached (409). **The `RESEARCH_AUTO_ON_CREATE` switch does not apply** to a person asking (`not_ready_reason(automatic=False)`); it only governs the hook on company create. The run starts `PLANNED` in the INTERACTIVE lane and the first step is sent; the answer is the run with its steps.
- **Get** returns the run, every step in order (status, attempts, calls, `addedEvidence`, short failure code), calls used against the budget (total and grounded), the stop reason and an estimated cost at list price (`cost.estimatedUsd`, grounded searches, calls with no known price). Any signed-in person may read. A run of a deactivated company is 404.
- **Get all** is newest first with the usual paging and filters (`company_id`, `status`, `lane`); no steps. `companyName` is shown but cannot be sorted or filtered on.
- **Cancel** is allowed for whoever started the run, the company's sales owner, MANAGER, ADMIN. A run that has ended is 409. Steps that never started become SKIPPED; evidence already stored stays. A cancelled run whose step is still in the queue does nothing when it arrives (tested). Because the cancel is a bulk update (no signal), the view writes the activity-log entry itself through `activity_log.signals.record_update` (field names only).
- **Privacy:** logs hold ids only; the override reason and the company name are never logged (tested, and in the sweep in `test_privacy_sweep.py`).
- **Not built (owner to say):** queue position (the master prompt mentions it; Redis list length per run is not cheap or exact), re-running a finished run's failed step only, and a way to enable the provider through the API (still the admin site).
- Real HTTP run on a throwaway server and database with a synthetic key and no worker: stranger 403, create 201 with the step list, second create 409, stranger cancel 403, cancel 200 with all steps SKIPPED, second cancel 409, nothing from the name or reason in the server log, activity log holds field names only. **Not verified:** a run that really executes after being created over HTTP (needs a worker; the steps themselves were run for real in R3 to R7).

## 15. Suggestion source (R9, built 2026-11-24)

`research/services/suggestion_source.py::ResearchSuggestionSource` (name `rules:research-v1`) is the first `SuggestionSource`. **Rules only: no model, no network, no cost.** It reads stored rows and returns drafts; `SuggestionIntake` stores them (INFERRED, deduplicated, identity gate applied). It never writes anything itself and never creates an action.

1. **Open conflict** -> a RESEARCH_GAP suggestion "Decide the conflict on <field>" (priority HIGH), citing the conflicting claims that are not RESTRICTED. Key `rules:conflict:<id>`.
2. **Open research gap** (reasons NEEDS_VERIFICATION, BELOW_THRESHOLD, AMBIGUOUS, UNAVAILABLE, UNKNOWN, in that order; RESTRICTED and CONFLICTING are left out) -> "Research: <field>" with the gap's description and recommended research as `missing_information`. At most 5. Key `rules:gap:<field id or 0>:<reason>`.
3. **TOP_OPPORTUNITY rows of the company's newest run** (never WHITE_SPACE) -> a NEXT_ACTION "Prepare a pitch: <title>", citing the row's own non-restricted claims of the same company. At most 3, best rank first. Held back by the intake as a research gap while identity is below 95 or no evidence is cited.

Run it for one company with `python manage.py suggest_for_company <company_id>` (prints counts and titles of the new ones; safe to repeat). **It is not run automatically:** not after a research run and not over HTTP. Owner to decide whether the end of a run should call it, and whether a button/endpoint is wanted.

- **Choices of mine (owner to confirm):** the three rules above and their caps; priorities (HIGH for conflicts, MEDIUM for NEEDS_VERIFICATION gaps and pitches, LOW otherwise); the dedupe keys have no run id, so a suggestion dismissed once stays dismissed, and a gap that is resolved and later reopens does not make a new suggestion; no OPENING_MESSAGE, APPROACH or TIMING suggestions (they need written text or send-time evidence, which only a model or a person can supply; nothing is invented). CONTACT_TO_APPROACH suggestions already come from the people step.
- **Privacy:** the log holds ids and counts only (the intake line), checked with a company name in the data.
- Real run on a throwaway database (a gap on `channels.retail_store_presence`): one RESEARCH_GAP suggestion, INFERRED, SUGGESTED, no action; a second run stored nothing new. **Not verified:** the source on a company that a real research run has filled (the pieces were each tested with real data in R3 to R7, the combination only with test data).

## 16. R10: stop rule, suggestions at run end, trade fairs (built 2026-11-24)

Three owner decisions of 2026-11-24, one slice, no migration.

- **Stop rule (replaced 2026-11-27: there is no evidence-based stop rule any more; see section 20).** Until then a run ended for no progress only when the last two *paid-search* steps added no evidence. A step counts as paid only when a grounded search really ran in it (a call row with `searches > 0`): plain model calls, page reads and a "search" the model answered from memory (no search ran, cost about $0.0001) never count. Cheap steps finding nothing no longer stop a run. The message is "no new evidence in the last two paid-search steps". Two related fixes: the "nothing left to do" check now comes before the no-progress check, so a run whose last step has run is always `STOPPED_THRESHOLDS_MET`; and a handler's own stop reason (identity not confirmed) is unchanged. **Cost consequence:** a run on a site that says little now goes on through every step (limited by the 20-call and grounded-search budgets), about $0.05 for the whole chain in the real run below.
- **Suggestions at run end.** `ResearchRuns.finish` calls `ResearchRuns._propose_suggestions`, which runs `ResearchSuggestionSource` through `SuggestionIntake` (section 15). It runs for every end except CANCELLED (a person who stopped it does not want more made from it), never raises, never changes how the run ended (a failure is logged as "Could not propose suggestions", ids only), and runs once because `finish` only acts once. Suggestions stay INFERRED and no action is created.
- **Trade fairs.** New draft dictionary row `events.recent_trade_fairs` (Recent Trade Fairs, BUSINESS_EVENTS_TRIGGERS, LIST, MANY, RESEARCH, DRAFT): the dictionary now has 145 rows (98 RESEARCH). New step `TRADE_FAIR` (`agents/trade_fairs.py`), registered between PEOPLE and NEWS: the news handler with other settings (`NewsEventsHandler` now reads its prefixes, fields, label and prompt from class attributes; `parse_news` takes `prefixes`). ONE grounded search `tradefair.find_events`; a line must start `Trade fair:`, name the company and be tied by Google to a cited page; an exact day is kept only if real, not future and not over 3 years old (usually only the year is known, so the date stays empty). Stored as `BusinessEvent` TRADE_FAIR (UNVERIFIED, never a buying trigger) with one claim; no judgement gaps; a gap `UNKNOWN` with the reason when nothing is found.
- Real run, Patagonia, throwaway database, `--max-grounded 6`: all 11 steps ran, $0.0486 for the run, 5 research-gap suggestions stored at the end (identity 65, so no pitch), no action. **The trade-fair, news and competition prompts were all answered from memory without searching** (searches 0), so they produced gaps, not facts; the "Use Google Search" sentence does not always make the model search. **Not verified:** a real trade-fair answer with cited pages; the whole chain on a company with a readable team page and capability list. Owner question for later: if the model keeps skipping the search, consider a different model setting or one combined search prompt.

## 17. Why the model skipped the search, and the fix (2026-11-24)

**Finding.** With the Google Search tool switched on, the model decides by itself whether to search. Google's documentation says only that the model "determines if a Google Search can improve the answer" and bills each query the model decides to run; it names no setting that forces a search. We measured it (real API, `gemini-3.5-flash-lite`, Patagonia, three repeats each, searches counted from `web_search_queries`):

| Prompt style | Searched |
|---|---|
| Our old command style: "Use Google Search; do not answer from memory. ... Reply with ONE short line in the form `Trade fair: ...` ... Only list items you found a page for." | 0 of 3 |
| The same with a system instruction "you MUST run Google Search" | 0 of 3 |
| The same at temperature 1 | 1 of 3 |
| The same on the bigger `gemini-3.5-flash` | 1 of 3 (and 3,512 thinking tokens when it did) |
| A question first, format after ("Which trade fairs has X (site) exhibited at ...? Answer as a bulleted list; start each bullet with `Trade fair:` ...") | 3 of 3 |
| The same for news and for competitors | 6 of 6 |
| A question with the multi-line facts block and a soft format | 3 of 3, but the answer was prose and ignored the format |

So the strict, format-heavy, "do not answer from memory" wording is what made it answer without searching (it treated the request as already answerable), and a model change or a system instruction did not help.

**Fix (built).** The news, trade-fair and competition prompts are now a plain question that names the company as `Name (domain, also known as ...)` (`PublicCompanyFacts.as_subject`, public facts only), followed by a short bullet format. The "found a page for" and "Use Google Search" sentences are gone: the code still refuses any line that Google does not tie to a cited page, so nothing weaker is stored. Real run through our own provider and parsers (Patagonia, throwaway database): all three steps searched; news kept 4 events with cited pages (a launch and three new stores), competition kept 8 brands, trade fair searched 3 times and kept nothing because the model said (with cited pages) that Patagonia has withdrawn from the big outdoor trade shows: a correct empty answer, stored as a gap. Retail channel and identity already searched and are unchanged.

**Cost consequence.** Now that the steps really search, the whole chain cost **$0.147** for the Patagonia run (before: $0.049 when three steps silently skipped). The trade-fair search ran 3 queries ($0.042), news 2 ($0.028), competition 1 ($0.014); the model chooses how many queries to run and each is billed. At that price about $45 a month for 10 companies a day and about $450 for 100 a day, before Google's 5,000 free searches a month (estimates at list price). `MAX_GROUNDED_CALLS_PER_RUN` (default 4) allows four searching steps: retail, trade fair, news, competition; an identity step that needs a search to find the domain uses one of them, so raise it to 5 if you want all four after that. **Not verified:** a company that does exhibit at fairs (the trade-fair parse on a positive answer was only tested with a sample), other models, how stable "question first" stays over many companies.

## 18. No separate limit on grounded searches (owner decision, 2026-11-24)

Every company should get all the searches its steps want, to find as many details as possible. `MAX_GROUNDED_CALLS_PER_RUN` is now optional and **unset by default**: a new run's `max_grounded_queries` is then the whole call budget (`MAX_SOURCE_QUERIES_PER_RUN`, 20), so no step is refused a search while the run still has calls. Set a number to bring the cap back, or 0 to switch paid searches off. **The total budget stays** and is now the only ceiling: the database requires searches to be part of the total, and it is the protection against a runaway run (a run makes about 13 calls on a normal company; about 10 of those are cheap page reads and plain calls, the searches are retail, trade fair, news and competition, plus one for the identity when no site is known). The cost per company is therefore whatever the model chooses to search: the real Patagonia run was $0.147 (section 17). The daily caps (`RESEARCH_MAX_RUNS_PER_DAY`, per user) and the per-minute Gemini limit are unchanged and are what bound the daily spend. Existing runs keep the limit they were created with. `research_company --max-grounded N` still sets a limit for one run. Tests: `test_runs.py` (whole budget when unset, refused only at the total, a set limit still applies), `test_config.py`.

## 19. Fixes after the first full manual review (Patagonia, 2026-11-24)

The owner ran all 11 steps on one company ($0.090, 26 claims, 28 gaps) and checked the output by hand. Three results were wrong or missing and are fixed:

1. **Trade fairs: a "we do not attend" statement was stored as a fair.** The model wrote `Trade fair: Patagonia has famously maintained a long-standing boycott of major industry trade shows...` inside our format, and the parser accepted it (named the company, tied to a cited page). Now a trade-fair line must hold a year from three years ago to next year, and may not contain a refusal word (`boycott`, `withdr`, `no longer`, `does not`, `has not`, `not attend/exhibit`, `skipp`, `absent`, `declin`, `pulled out`, `stopped`, `ceased`, `refus`, `shifted away`, `instead of`). Implemented as `parse_news(require_year=, refusals=)` with class settings on `TradeFairHandler`; news lines are unchanged. **Limit:** the refusal words are a heuristic; a line that says the opposite in other words and still names a recent year would pass. The honest check stays the manual one.
2. **Retail partners were missing because the model skipped the search** (the retail prompt was still command-style: 0 searches, no cited page, gaps). Now a plain question first (`Which retailers or marketplaces sell the products of Name (domain)? Answer as a bulleted list...`). Real check: 2 searches, cited seller found. The identity step's domain-finding prompt was not changed (it was not used in that run because the domain was given).
3. **Website menu labels were stored as product categories** (Women's, Men's, Kids', Gift Guide, Activism, Sports). `product_category` drops an item made only of customer-group or menu words and keeps any item with a word that names a product: `Packs & Gear`, `Food & Beer` (Patagonia Provisions is a real product line), `Used Clothing` stay. The list is `MENU_WORDS` in `agents/product.py`; owner can change it.

**Not built, owner to decide (found in the same review):**
- **Headquarters details.** A Google search "patagonia.com headquarters" shows city, state, street address, phone and the company LinkedIn page (AI Overview citing LinkedIn, Wikipedia, ZoomInfo). Our COMPANY step reads only the company's own pages, which do not say, so city, state, address, country and LinkedIn stay gaps. A grounded "where is it headquartered" question (one search, about $0.014 to $0.03) would fill them with cited pages. Not built.
- **Staff contact list.** `dealer.patagonia.com/Resources/documents/sales-rep-contact-list` is a public PDF with names, job areas, emails and phone numbers. Today the people step reads only web pages (not PDFs) and never stores an email or phone (a rule; the two fields get a NEEDS_VERIFICATION gap), and the retention and erasure rule for named people is still undecided, so nothing was built. Decide that rule first.

## 20. Headquarters search and staff-list search with PDFs (built 2026-11-24)

Owner decisions: build both; **store staff emails and phones (no erase command yet)**; **collect everyone on a list (cap 30)**; **add `pypdf`** (pinned `7.1.1`, pure Python, BSD); **resolve Google's citation links** despite their robots.txt (narrow exception, setting `RESOLVE_GROUNDING_LINKS`, default true).

**Headquarters (`agents/headquarters.py`, inside the COMPANY step).** After the company's own pages are read, ONE grounded question ("Where is X (domain) headquartered? Answer as a bulleted list ... `City:` `State:` `Address:` `Country:` `LinkedIn:`") fills what the site did not say: city, state, street address, country, company LinkedIn page. A line is kept only if Google ties it to a cited page and the value looks like its label (a country must be a known country and is stored as its ISO code; an address needs a number; a LinkedIn address must be a `linkedin.com/company/<name>` page cited from linkedin.com whose name matches the company, so the numeric `linkedin.com/company/665858` that Google gave for Patagonia is correctly refused). Claims are UNVERIFIED with the cited page as source; source category by site: own domain OFFICIAL_COMPANY, linkedin PROFESSIONAL_NETWORK, `.gov` GOVERNMENT_REGISTRY, known company-data sites (craft.co, skrapp.io, zoominfo.com, dnb.com ...) B2B_DIRECTORY, anything else (Wikipedia) NEWS_PRESS as a placeholder for the owner to confirm. Fields the site already answered in this run are not asked for again, and nothing is asked when none is missing. The company's main phone number is not collected (no dictionary field). Real result for Patagonia: Ventura, California, 259 W Santa Clara St, US, with cited pages (Wikipedia, craft.co, skrapp.io); LinkedIn stayed a gap. Label `company.find_headquarters`, about $0.014 to $0.03.

**Staff lists (`agents/staff_lists.py`, inside the PEOPLE step).** (1) ONE grounded question asks which pages or PDFs of the company's own site list its sales reps or staff with contact details (`people.find_staff_lists`). (2) Google answers with a redirect link whose robots.txt (`Disallow: /grounding-api-redirect`) forbids fetching it; with the setting on, `WebsiteFetcher.resolve_grounding_link` makes ONE request to exactly that host and path, never follows it, and reads only the `Location` address (logged as `people.resolve_link`, outcome only). Only citations whose site is the company's own domain are resolved, and only a resulting address on the company's own domain is fetched, under every normal rule (that site's robots.txt, public addresses only, size limit). The model's own text is never trusted for an address (a real test: it invented `patagonia.com/sales-reps.html`, a 404). (3) A PDF is read as text (`allow_pdf`; at most 40 pages and 40,000 characters; encrypted, image-only and broken files are refused with `PDF_ENCRYPTED`, `PDF_NO_TEXT`, `PDF_UNREADABLE`); web pages and PDFs are cached per run. (4) One plain call (`people.extract_staff`, output limit 8,192 tokens because a 30-person list is about 3,500 tokens of JSON; the default 2,048 had cut a real reply off mid-sentence) returns each person with a quote. (5) Checks before anything is stored (`parse_staff`): the quote is on the document and at most 500 characters; the name is in the quote and looks like a person (list headings like "Sales Reps" are refused); a title is kept only if it is on the document, at most 8 words, holds a role word and no heading words; **an email is kept only if it is in that quote, on the company's own domain, and its first part contains the person's first or last name** (so a neighbour's address is never attached); **a phone only if its digits are in that quote and the quote holds at most two numbers**; at most 30 people.
Storage: new draft dictionary row `people.public_staff_contacts` (LIST, MANY, personal data; now 146 rows): one claim per person, value `Name, Title | email | phone`, source the document, quote the person's entry. The best buying or executive person who has them also fills `people.decision_maker_public_email` and `_phone`; a person on both a team page and a list keeps the team page's title and gains the list's contact details; people marked do-not-contact are dropped from both; contact suggestions are made as before. Gaps say why (no website, no grounded search left, no cited page, no staff document on the company's site, document unreadable with its short code, nothing usable). Nothing from a person's entry is ever logged; the log has counts only.
Real result for Patagonia: the dealer PDF `dealer.patagonia.com/Resources/documents/sales-rep-contact-list` was found, resolved, fetched (6,010 characters) and 30 people stored with emails and phones (spot-checked against the owner's screenshot); about $0.020 for this part; whole run $0.100.

**Limits and open points (owner):**
- **No erase command.** Claims are append-only, so a named person cannot be removed yet. The people step stays testing-only until that exists. Decide: an `erase_person` command that deletes one person's claims, their source quote and any suggestion.
- **Titles are approximate.** A PDF list gives headings and areas, not titles; the model reads them ("Sales Rep" for everyone under a "Sales Reps" heading). The claim's quote is the real record.
- **Citation links.** Resolving them goes against the letter of Google's robots.txt (owner approved); switch off with `RESOLVE_GROUNDING_LINKS=false`, then only pages the company's own site links to are read. Not verified: whether Google allows programmatic use of these links in its terms.
- **A bug found on the way and fixed:** a server sending a malformed `Location` header (`javascript:alert(1)`) made httpx raise `InvalidURL` before our checks, which would have crashed the step; it is now refused with `BAD_URL` (affects every page fetch).
- **Not verified:** staff lists on other companies' sites (one company, one PDF); scanned PDFs (refused); JavaScript-only pages.

## 21. Marketplace filing, a retry for searches that did not search, and a profile search (built 2026-11-24)

Found in the first run on `tanshuvaidik.com` (a site built with JavaScript: our reader saw only the page title). Three changes, owner-approved:

1. **B2B marketplaces are marketplaces.** IndiaMART was filed as a "key retail customer" because the marketplace list lacked it. `B2B_MARKETPLACES` (faire, alibaba, indiamart, tradeindia, exportersindia, thomasnet, globalsources, madeinchina, dhgate, tradekey, ec21, kompass) are now part of `MARKETPLACES` (names compared in lower case without spaces or hyphens), the claim lands in `channels.marketplaces` with source category B2B_DIRECTORY, and the match works from the cited site as well as from the name.
2. **A search that ran no search is asked once more.** `StepContext.ask(..., retry_prompt=)`: when the answer shows no search (`search_queries` empty) the question is asked ONE more time with a shorter wording (cost label `<label>.retry`) and the answer that searched is used. Measured on the real API for this small brand: the long wording searched 2 times in 6, the short plain question 6 in 6 (15 in 18 with the format line the parsers need). The retry never fails a step: if there is no budget, the limiter holds, the provider fails or it does not search either, the first answer is kept. Every search step has its second wording: news, trade fair, retail, competition, headquarters and the staff-list search. **Cost:** a retry that does not search costs about $0.0001; one that does costs about $0.014 per search, and it counts as one call of the run's budget, so **the default `MAX_SOURCE_QUERIES_PER_RUN` is now 40** (was 20; a full run makes about 25 calls).
3. **Profile search.** `agents/search_profile.py`: when the site left any field of the step empty, the step asks ONE plain question and keeps a line only if Google ties it to a cited page and the value fits its label. COMPANY: business type (at most 8 words) and online store (an address on the company's own site only); BUSINESS_MODEL: business model, distribution, own brand; PRODUCT: main product and product categories (menu words dropped as before, at most 10). A fact the site gave in this run is never replaced; only the empty fields are filled; claims are UNVERIFIED with the cited page as source (category by site, as for the headquarters). Labels `company.find_profile`, `business_model.find_profile`, `product.find_profile`, about $0.014 to $0.03 each. **Cost choice:** the question is asked when ANY field of the step is empty (not only when the site gave nothing), so a normal site with a few gaps also costs up to three more searches (about $0.04 to $0.09 per company).

Real run on `tanshuvaidik.com` (throwaway database): 21 claims (13 before), $0.129, 19 calls: business type (brand), online store, business model, distribution, own brand, product main category and six categories, IndiaMART under marketplaces, headquarters (Panipat, Haryana, India) and an expansion event (found by the retry of the news question). Not found this time: competitors (both wordings ran no search; the model's behaviour varies between runs), trade fairs, staff lists. **Not verified:** the correctness of these answers (the owner checks by hand); a second company; how often the retry helps over many companies. The staff, news and competition answers can still come back empty for a small brand.


## 20. No step is skipped for lack of evidence (owner, 2026-11-27)

A real run on TANSHU VAIDIK stopped after PEOPLE because RETAIL_CHANNEL and PEOPLE (the last two paid-search steps) found nothing, so TRADE_FAIR, NEWS_TRIGGER, COMPETITION and TANSHU_FIT were skipped. The run before it, with the same company, ran all 11 steps and stored 27 claims instead of 16: the same retail question found a marketplace once and not the next time, because the model's search varies. Two empty steps say nothing about whether competitors, fairs or news exist.

Decision: the "two paid-search steps without evidence" rule is removed (`ResearchRuns.advance`). Every planned step now runs. A run still ends early only for: the call budget (`STOPPED_BUDGET`), a person cancelling it, a step failing for good, or a handler's own stop reason (identity not confirmed). `STOPPED_NO_PROGRESS` stays as the status for the handler case. **Cost consequence:** a run always makes every search the steps ask for, so a thin company costs the same as a rich one (about $0.13 to $0.15 at list price, bounded by `MAX_SOURCE_QUERIES_PER_RUN`).

## 21. Searches must search: an escalating ladder, and a sourcing question (owner, 2026-11-27)

Owner request: research must use search, not the model's memory, and find as many details as possible. Google's grounding tool cannot be forced on (there is no "always search" setting for it; tested earlier: a system instruction 0 of 3), so `StepContext.ask` now tries up to four wordings, stopping at the first that really ran a search (`search_queries` not empty): the step's own question, its `retry` wording (where it has one), the same question with a short instruction after it (`SEARCH_NUDGE`: "Look this up with a web search before answering; do not answer from memory."), then the first wording with that instruction. The question always comes first (the shape that searched in the 2026-11-24 measurements). Labels in the cost report: `<label>`, `.retry`, `.nudge`, `.nudge2`. An attempt that does not search costs about $0.0001 (nothing billed for a search that did not run), so only searches that ran cost $0.014 each. A later attempt never fails the step; if none searches, the first answer is kept, and a line is evidence only when Google ties it to a cited page, so a memory answer still never becomes a claim. Applies to every grounded question: identity domain search, headquarters, profile questions, retail, staff lists, trade fairs, news, competition.

New: SOURCING asks `sourcing.find_profile` (made in, production type, certifications) when its site fields are empty, like company, business model and product (`agents/sourcing.py`). Default `MAX_SOURCE_QUERIES_PER_RUN` raised 40 -> 80 so the extra attempts and questions never run a run out of calls (the paid searches stay bounded by the same budget).

Real run, TANSHU VAIDIK (review database, 2026-11-27): all 11 steps, 31 claims (16 and 18 in the two runs before), 23 of 80 calls, 16 paid searches, $0.229 at list price. Sourcing now has India, a supplier type and six certifications; competition 8 brands (only the `.nudge` attempt searched); trade fairs 1; news, marketplace, people, LinkedIn still empty (nothing cited). **Not verified by a person:** the cited pages behind the certifications and the trade-fair line (the trade-fair value is hedged text: "Bharat Tex (or associated textile exhibition directory event...", which should probably be refused); whether the escalation keeps working over many companies.

## 22. GLEIF legal-entity lookup (built 2026-12-03)

**Source facts** (GLEIF API documentation and LEI Data Terms of Use, read 2026-12-03): `https://api.gleif.org/api/v1`, no key, free, data under CC0 1.0, 60 requests a minute per user. The documentation warns that a name match does not show the LEI belongs to the entity you mean.

**Where it runs:** inside the IDENTITY step, after the website was read (so the company's country may be known). Code: `research/providers/gleif.py` (client, limiter at 50 a minute, call log with cost 0), `research/agents/legal_entity.py`. It does not use the run's call budget. Any failure becomes a gap or a log line and never repeats the step's paid calls.

**Switches (both needed):** `GLEIF_BASE_URL=https://api.gleif.org/api/v1` (https only) and the `GLEIF` provider enabled by an ADMIN in the admin site. The five dictionary fields must be loaded (`load_field_dictionary`).

**What is sent:** the company's name without its legal form. Nothing else.

**Matching:** the record's legal name or another name must equal the company's name (or a legal, trading or former alias) once legal forms are removed. With a known country, the legal or headquarters address must be in it.

| Result | Stored |
|---|---|
| Exactly one ACTIVE match in the known country, or a person's PRIMARY entity | candidate, legal name, LEI, direct and ultimate parent |
| Several matches, unknown country, or an inactive entity | candidates only (at most 5), plus a gap |
| Same name only in other countries, or no exact name | a gap |

Claims are UNVERIFIED with source type `REGISTRY_GLEIF`. Links are CANDIDATE: nothing becomes PRIMARY or VERIFIED, a REJECTED link is left alone, and **identity confidence is not changed** (the points are a business rule). A stored `LegalEntity` row is refreshed only with the readable registry and legal-form names.

**Limits:** only the first 50 search results are read; GLEIF's name filter is the only search used (fuzzy completion is not); many companies have no LEI; there is no API for a person to mark a candidate PRIMARY or REJECTED (admin site only).

**Real check (throwaway database, public names):** Apple Operations International (IE) filled name, LEI and Apple Inc. as both parents; Apple Inc. and Nestlé S.A. filled name and LEI, no parent reported; "Patagonia" with no country stored two candidates (Cayman Islands, France) and an ambiguity gap; "Patagonia Works" had no exact match. Calls took 0.5 to 1.3 seconds.

## 23. GLEIF: every detail of the matched entity (built 2026-12-03, owner: 'pull all details')

**At once, from the record already received (no extra call):** legal and headquarters address, jurisdiction, registration number, entity status and category, incorporation date, LEI registration status and next renewal, BIC codes, other names (previous names become `FORMER_NAME` aliases, trading names `TRADING_NAME`). City and corporate office address are filled only when the company has no value, because a differently written second value would become a conflict; the registry headquarters address always has its own field.

**In the background** (`research.gleif_details`, bulk queue; or `manage.py gleif_details <company_id> [--entity ID] [--refresh]`): every link the record carries (parents or the reporting exception, direct and ultimate children and their relationship records, ISINs, change history, managing LOU, LEI issuer and its jurisdiction lists) with every page, plus registration and validation authority, legal form, jurisdiction, regions and countries. Responses are stored as received in `legal_entity_registry_page`. Slices of 30 calls, 60 s apart; at most 500 pages per dataset (then marked incomplete); a link that fails three times is given up and the others carry on; pages older than 30 days are read again when the fetch next runs. When complete: readable registry and legal-form names, state name (only if empty), up to 100 direct subsidiaries in `identity.subsidiaries`, and the reason a parent is not reported in the gap.

**Which entities:** the confirmed one (see section 22). Candidates and parents keep their record only.

**Reading it:** `GET companies/legal_entity/get/?company_id=` (entities, parents, datasets and completeness) and `GET companies/legal_entity/data/get/?company_id=&legal_entity_id=&dataset=&page=` (one stored page).

**Dictionary:** 14 more fields (165 rows in the CSV). **Migration:** `companies/0003`.

**GLEIF behaviour found on real calls:** a single-record link given a page size answers HTTP 500; the issuer-jurisdictions next link carries `sort=countryCode`, which GLEIF refuses (retried without it).

## 24. Apollo enrichment (built 2026-12-03)

**Source facts** (docs.apollo.io and apollo.io/terms/api, read 2026-12-03): base `https://api.apollo.io/api/v1`, key in `x-api-key`. Credits: people search 0 (masked last names, no email or phone); company enrichment 1 per company; job postings 1 per page; people enrichment 1 per person when data is found, plus 8 for a mobile phone. Limits are per team and per endpoint; the smallest plan allows 50 a minute, 200 an hour, 600 a day. Free accounts need a work email and may have further conditions. The API terms license it for internal business use, forbid giving third parties access, and forbid use that lets a third party train AI models with Apollo data. **Owner to check:** whether your Apollo agreement covers using it inside TradePilot, especially if others use TradePilot.

**Where it runs:** its own last step (`EVIDENCE` agent slot), only when a run gets past identity. Needs the company's website domain. Code: `research/providers/apollo.py`, `research/agents/apollo.py`.

**Switches:** `APOLLO_API_KEY` and the `APOLLO` provider enabled by an ADMIN. `APOLLO_MAX_CREDITS_PER_DAY` (20). `APOLLO_MAX_PEOPLE_PER_COMPANY` (5).

**Company:** enrichment is accepted only when Apollo's domain equals ours and the name matches. Facts go to company, digital and job-posting fields as UNVERIFIED `ENRICHMENT_APOLLO` claims (licensed source); a one-value field is written only when empty. Responses are kept in `company_provider_record` and not bought again for 30 days; `GET companies/provider_data/get/?company_id=`.

**People (owner decision 2026-12-03: at most 5, only for what web research did not find):** needed = a missing buyer, a missing executive, or no decision-maker email in any people email field. A buyer or executive web research named without an email is matched by name first (confidence above low, same name); then free-search candidates that fill a need, buyers first; it stops as soon as nothing is missing; at most the limit per company in 30 days; the first verified email also fills `people.email_1` and `people.contact_person`. With the limit 0 the free search only opens a gap with the count. A refused people lookup (HTTP 401 or 403) opens a gap saying so and what is still missing. For each person: name, title and a verified work email on the company's domain; never a phone or personal email; do-not-contact people dropped; Apollo's person records are not stored. **These claims cannot be erased yet** (no erase command).

**Not sent to any model.** Not built: bulk endpoints, company search, news search, waterfall and phone reveal, CRM endpoints.

**Command:** `manage.py apollo_enrich --check` (free key test) or `apollo_enrich <company_id>`. **Migration:** `companies/0004`. **Dictionary:** 12 more fields (177 rows). **Real calls (2026-12-03, Free plan key):** company enrichment and job postings work (Apple: 2 credits, 11 fields, 100 of 4,937 postings, one page); people search and people enrichment answer HTTP 403 (not included in the Free plan), so people lookups are **not verified**.

## 25. Quality rules on web research (built 2026-12-03, from the Apple Inc. run)

`research/agents/quality.py`. Rules only reject or tidy; a rejected value leaves the field to another source or a gap. A button or menu line ("Find an Apple Store ... near you": a question, a phrase such as "near you", or a command word followed by a word addressed to the reader) and a bare yes/no are not facts, on the site or in a cited search. Lists are split outside brackets, "(such as ...)" examples are removed, a leading "and" and empty tails are dropped. The main product category must be one category, not a list. One name fills only one of the buying, procurement, category-buyer and quality roles (the rest get a gap). Nothing is stored whose only citation is a site anyone can post to (reddit, quora, scribd, slideshare, studocu, coursehero, brainly, answers.com, pinterest, fandom): the list is my choice.

**Checked** by replaying the 75 web claims of Apple run 24: 9 would now be rejected and the broken list items come out whole. **Not verified:** a new paid run with these rules; whether other bad values exist on other companies. **Not addressed:** estimates cited to weak but not user-generated sites (revenue), and repeat runs marking differently worded values as conflicting.

## 26. Repeat runs and erasing a person (built 2026-12-03)

**Repeat runs:** a web search answer from a later run replaces the search answer of an earlier one, and a website page read again with changed content replaces what that page said before (single-value fields). A person's entry, a VERIFIED claim, a claim already in a conflict, other kinds of source (registry, Apollo, a different page) and two answers within one run are compared as before. Conflicts already open stay for a person to decide. The same-page rule goes slightly beyond the search-only rule first suggested.

**Erasing a person:** `manage.py erase_person --name "Full Name" [--email] [--phone]` shows what would be removed; add `--confirm --by <admin email>` to do it (ADMIN only, cannot be undone). It deletes every claim naming the person or their address (the one exception to append-only evidence), rebuilds the profile, anonymises contacts, replaces mentions in every other text and JSON column, and stores only hashes (`erased_person`, migration `evidence/0003`) so research does not collect them again. **Not reached:** backups and database copies, log files, uploaded files, shell history of the command itself, provider records, names written another way ("Smith, Dana", initials), or the title stored separately from a name. A person with the same full name as the one erased is also removed and blocked.
