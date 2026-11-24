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
