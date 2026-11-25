# Scoring configuration review (S-5)

Status (2026-11-24): a **DRAFT** `ScoringConfig` v1 exists in the dev database. It is **not ACTIVE**, nobody has approved it, and no scoring engine exists yet, so no score is computed. Every number below is a placeholder chosen with the owner's "recommended" answers; the business replaces them after seeing real data.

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
- How each dimension's 0 to 100 value is derived from profile fields and evidence (scoring engine, not built; needs its own slice).
- Activation: an ADMIN activates in the admin site (`ScoringConfig.activate`); after activation the config is frozen and a change is a new version. Activating before the engine exists has no effect on any score.

## Scoring engine (built 2026-11-24, first slice)

`ScoringEngine.score_company(company_id)` in `tradepilot_apps/scoring/services/scoring_engine.py`, run with `python manage.py score_company <company_id>`. On request only; no endpoint yet; no model call, no network, no cost.

- **Needs an ACTIVE config.** An ADMIN activates one in the admin site; the engine never does. Each run stores a new `OpportunityScore` (SYSTEM) with 11 components; earlier scores stay.
- **Dimension value = evidence-weighted coverage** (owner decision). The input fields per dimension and the status points (VERIFIED 1.0, USER_PROVIDED 0.8, INFERRED 0.5, UNVERIFIED and CONFLICTING 0.3) are in `scoring/services/coverage_rules.py`. They are the agent's proposal, to be confirmed. A dimension with no known input has no value (never zero) and says why.
- **This measures how completely and reliably we know the company, not commercial fit.** The explanation text says so on every score. A fit rule needs business definitions per dimension.
- `EXISTING_RELATIONSHIP_STRENGTH` = share of ten engagement facts people recorded (from the engagement summary; never evidence claims). `DATA_EVIDENCE_CONFIDENCE` = average backing of the researched fields that have a value.
- **Overall** = weighted average of the dimensions with a value, weights renormalised to 100 (stored as `weight_used`); empty below `minimum_known_dimensions`; tier from the thresholds (inclusive cut-offs), empty when none are set. A value resting only on a RESTRICTED source does not count; a person's entry (no source row) does.
- Not built: score endpoints, automatic scoring after a research run, fit rules, a dashboard.
