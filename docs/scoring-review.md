# Scoring configuration review (S-5)

Status (2026-12-03): in the local dev database **v2 is ACTIVE** (the values under "v2" below), activated on the owner's instruction and recorded under the ADMIN account that approved v1; v1 is RETIRED. Both are frozen: a change is a new version. Scores are made on request and after every research run. The table of owner answers below describes v1. The server database is separate.

## Owner answers (2026-11-24)

| Question | Answer |
|---|---|
| Dimension set | The mandated 11 (`ScoreDimension`). The UI's other scores (Account Fit, Buying Intent, Opportunity, the six sub-scores) are not separate dimensions. |
| Weights | Equal start, as a DRAFT: 9.09 for ten dimensions and 9.10 for `DATA_EVIDENCE_CONFIDENCE` (sums to exactly 100). |
| Formula | Weighted average of the dimensions that have a value; unknown ones are left out and the weights renormalised; empty overall score below the minimum known dimensions; data confidence always shown. |
| Tiers | HIGH 70 and above, MEDIUM 40 to 69, LOW below 40 (placeholder). |

## My assumptions (owner to confirm)

- `minimum_data_rules.minimum_known_dimensions` = **6** of 11. The owner did not name a number; this is my placeholder.
- A dimension value is 0 to 100 and needs a rationale; a null value needs an insufficient-data reason (already enforced by the component model).
- Dimension `DATA_EVIDENCE_CONFIDENCE` is itself weighted, as the mandated list includes it.

## What is still open

- Real weights, the minimum-known-dimensions number and the tier cut-offs (business).
- The status points and the input fields per dimension (`coverage_rules.py`), and any real fit rules.
- Activation: an ADMIN activates in the admin site (`ScoringConfig.activate`); after activation the config is frozen and a change is a new version. The API route is `PUT api/v1/scoring/config/activate/` (ADMIN only). A new version is created as a DRAFT in the admin site.

## Scoring engine (built 2026-11-24, first slice)

`ScoringEngine.score_company(company_id)` in `tradepilot_apps/scoring/services/scoring_engine.py`, run with `python manage.py score_company <company_id>`. On request (command or `scoring/score/create/`) and after a research run; no model call, no network, no cost.

- **Needs an ACTIVE config.** An ADMIN activates one in the admin site; the engine never does. Each run stores a new `OpportunityScore` (SYSTEM) with 11 components; earlier scores stay.
- **Dimension value = evidence-weighted coverage** (owner decision). The input fields per dimension and the status points (VERIFIED 1.0, USER_PROVIDED 0.8, INFERRED 0.5, UNVERIFIED and CONFLICTING 0.3) are in `scoring/services/coverage_rules.py`. They are the agent's proposal, to be confirmed. A dimension with no known input has no value (never zero) and says why.
- **This measures how completely and reliably we know the company, not commercial fit.** The explanation text says so on every score. A fit rule needs business definitions per dimension.
- `EXISTING_RELATIONSHIP_STRENGTH` = share of ten engagement facts people recorded (from the engagement summary; never evidence claims). `DATA_EVIDENCE_CONFIDENCE` = average backing of the researched fields that have a value.
- **Overall** = weighted average of the dimensions with a value, weights renormalised to 100 (stored as `weight_used`); empty below `minimum_known_dimensions`; tier from the thresholds (inclusive cut-offs), empty when none are set. A value resting only on a RESTRICTED source does not count; a person's entry (no source row) does.
- **After a research run** (2026-12-03): every run that ends, except a cancelled one, stores one score linked to the run. Nothing happens when no config is ACTIVE or the company is deactivated; a scoring failure is logged and never changes how the run ended.
- Not built: fit rules, a dashboard.

## Review against real data (2026-12-03, read-only copy of the dev database)

Five test companies have 10 or more filled fields (three of them are the same real brand, so the sample is small).

| Finding | Consequence |
|---|---|
| Every researched value is UNVERIFIED (0.3 points) | Research alone cannot take a dimension above 30. Observed overall scores: 13 to 21. HIGH 70 and MEDIUM 40 are out of reach, so every company is LOW. |
| `DATA_EVIDENCE_CONFIDENCE` is 30 for all of them | It does not separate companies, and it lifts a thin profile. |
| `EXISTING_RELATIONSHIP_STRENGTH` has data for none | Left out and renormalised. |
| `GROWTH_TRIGGER` 1 of 5, `PRICE_FIT` 3 of 5 (value 6) | Weak inputs. |
| A dimension with nothing known is left out, not counted as zero | Learning the first small fact in a new dimension can lower the overall score. The minimum of 6 stops very thin profiles from getting a score. |

### v2 (activated 2026-12-03)

| Dimension | v1 | v2 |
|---|---|---|
| PRODUCT_FIT | 9.09 | 18 |
| SOURCING_FIT | 9.09 | 14 |
| CHANNEL_FIT | 9.09 | 12 |
| COMPANY_FIT | 9.09 | 10 |
| GROWTH_TRIGGER | 9.09 | 10 |
| DECISION_MAKER_ACCESS | 9.09 | 10 |
| MARKET_FIT | 9.09 | 8 |
| EXISTING_RELATIONSHIP_STRENGTH | 9.09 | 8 |
| PRICE_FIT | 9.09 | 6 |
| SUSTAINABILITY_FIT | 9.09 | 4 |
| DATA_EVIDENCE_CONFIDENCE | 9.10 | 0 (still shown, not counted) |

Minimum known dimensions: 6 (a dimension with weight 0 does not count towards it). Priority tiers: none until verified or user-entered data exists. On the sample, overall scores move from 13-21 to 10-19.
