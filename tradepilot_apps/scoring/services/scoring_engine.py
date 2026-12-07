from decimal import ROUND_HALF_UP, Decimal

from tradepilot_apps.common.exceptions import BusinessRuleError, NotFoundError, ValidationErrors
from tradepilot_apps.common.models import ComplianceStatus, ScoreDimension, VerificationStatus
from tradepilot_apps.companies.models import Company
from tradepilot_apps.dictionary.models import FieldDefinition, OwnerType
from tradepilot_apps.evidence.models import ProfileField
from tradepilot_apps.notes_actions.services.engagement import EngagementSummary
from tradepilot_apps.scoring.models import OpportunityScore, PriorityTier, ScoredByType, ScoringConfig
from tradepilot_apps.scoring.services import coverage_rules as rules

DEFAULT_MINIMUM_KNOWN = 1
SYSTEM_BASIS = "Values measure how completely and reliably the profile is known (evidence-weighted coverage), not commercial fit."
MANUAL_BASIS = "Values were entered by a person."
NOT_SCORED = "Not scored by the person who entered this score"


def _filled(value) -> bool:
    return value is not None and value != "" and value != [] and value != {}


def _round(number: Decimal) -> int:
    return int(number.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


class ScoringEngine:
    """Turns one company's profile into the eleven dimension values and an overall score, under the ACTIVE config.

    Rules (see `coverage_rules.py`): a dimension's value is evidence-weighted coverage of its input fields. A dimension
    with nothing known has no value (never zero). The overall score is the weighted average of the dimensions that have
    a value, with their weights renormalised to 100, and stays empty when fewer than the config's minimum are known.
    Nothing here calls a model or the network, and no value is invented. A profile value that rests only on a
    RESTRICTED source does not count (the same rule as the profile read)."""

    @staticmethod
    def score_company(company_id: int, research_run_id: int | None = None) -> OpportunityScore:
        config = ScoringConfig.get_active()
        if config is None:
            raise BusinessRuleError("No scoring config is ACTIVE; an ADMIN must approve one before a company can be scored")
        if not Company.objects.filter(pk=company_id, is_active=True).exists():
            raise NotFoundError("Company not found")
        fields = ScoringEngine._visible_fields(company_id)
        labels = ScoringEngine._labels()
        components = [ScoringEngine._coverage(dimension, keys, fields, labels) for dimension, keys in rules.INPUTS.items()]
        components.append(ScoringEngine._relationship(company_id))
        components.append(ScoringEngine._confidence(fields))
        overall, tier, explanation = ScoringEngine._overall(config, components)
        return OpportunityScore.record(
            company_id=company_id, config_id=config.pk, scored_by_type=ScoredByType.SYSTEM, components=components,
            overall_score=overall, priority_tier=tier, explanation=explanation, research_run_id=research_run_id,
        )

    @staticmethod
    def score_manually(
        company_id: int, scorer, values: dict[str, tuple[int, str]], recommended_product: str | None = None,
        recommended_next_action: str | None = None, pitch_angle: str | None = None,
    ) -> OpportunityScore:
        """Stores a person's score: {dimension: (value, rationale)}. The overall score and tier are calculated with the
        ACTIVE config exactly as for a system score, so both read alike; a dimension left out has no value. Too few
        dimensions for an overall score is refused, so a person's score always has one."""
        config = ScoringConfig.get_active()
        if config is None:
            raise BusinessRuleError("No scoring config is ACTIVE; an ADMIN must approve one before a company can be scored")
        components = [
            {"dimension": dimension, "value": values[dimension][0], "rationale": values[dimension][1]} if dimension in values
            else {"dimension": dimension, "value": None, "insufficient_data_reason": NOT_SCORED}
            for dimension in ScoreDimension.values
        ]
        overall, tier, explanation = ScoringEngine._overall(config, components, MANUAL_BASIS)
        if overall is None:
            raise ValidationErrors([{"components": [explanation]}])
        return OpportunityScore.record(
            company_id=company_id, config_id=config.pk, scored_by_type=ScoredByType.MANUAL, scored_by=scorer,
            components=components, overall_score=overall, priority_tier=tier, explanation=explanation,
            recommended_product=recommended_product, recommended_next_action=recommended_next_action, pitch_angle=pitch_angle,
        )

    @staticmethod
    def _visible_fields(company_id: int) -> dict[str, dict]:
        """key -> {status, owner, claim_ids} for every filled profile field that has at least one non-restricted claim."""
        found = {}
        queryset = ProfileField.objects.filter(company_id=company_id).select_related("field_definition").prefetch_related("selected_claims__source")
        for field in queryset:
            if not _filled(field.value):
                continue
            claims = [c for c in field.selected_claims.all() if c.source is None or c.source.compliance_status != ComplianceStatus.RESTRICTED]  # a person's entry has no source
            if not claims:
                continue
            found[field.field_definition.field_key] = {
                "status": field.verification_status, "owner": field.field_definition.owner_type, "claim_ids": [c.pk for c in claims],
            }
        return found

    @staticmethod
    def _labels() -> dict[str, str]:
        """field key -> the label people see (newest live version); a key with no row is shown as written."""
        return {row["field_key"]: row["label"] for row in FieldDefinition.get_all_live(["field_key", "label", "dictionary_status"])}

    @staticmethod
    def _coverage(dimension: str, keys: list[str], fields: dict[str, dict], labels: dict[str, str]) -> dict:
        shown = lambda names: ", ".join(labels.get(name, name) for name in names)  # noqa: E731
        known = [key for key in keys if key in fields]
        if not known:
            return {"dimension": dimension, "value": None,
                    "insufficient_data_reason": f"None of the {len(keys)} input fields has a value: {shown(keys)}"}
        points = sum(rules.STATUS_POINTS.get(fields[key]["status"], 0.3) for key in known)
        by_status = {}
        for key in known:
            by_status[fields[key]["status"]] = by_status.get(fields[key]["status"], 0) + 1
        missing = [key for key in keys if key not in fields]
        rationale = (f"{len(known)} of {len(keys)} input fields have a value ({', '.join(f'{n} {s}' for s, n in sorted(by_status.items()))})"
                     + (f"; missing: {shown(missing)}" if missing else ""))
        claim_ids = sorted({pk for key in known for pk in fields[key]["claim_ids"]})
        return {"dimension": dimension, "value": _round(Decimal(str(points)) * 100 / len(keys)), "rationale": rationale,
                "evidence_claim_ids": claim_ids}

    @staticmethod
    def _relationship(company_id: int) -> dict:
        dimension = ScoreDimension.EXISTING_RELATIONSHIP_STRENGTH
        values = EngagementSummary.for_company(company_id)["fields"]
        known = [name for name in rules.ENGAGEMENT_INPUTS if _filled(values[name]["value"]) and values[name]["value"] is not False]
        if not known:
            return {"dimension": dimension, "value": None,
                    "insufficient_data_reason": "No outreach, meeting, sample or quotation has been recorded for this company"}
        total = len(rules.ENGAGEMENT_INPUTS)
        return {"dimension": dimension, "value": _round(Decimal(len(known)) * 100 / total),
                "rationale": f"{len(known)} of {total} engagement facts recorded by people: {', '.join(rules.ENGAGEMENT_LABELS[name] for name in known)}"}

    @staticmethod
    def _confidence(fields: dict[str, dict]) -> dict:
        dimension = ScoreDimension.DATA_EVIDENCE_CONFIDENCE
        researched = {key: item for key, item in fields.items() if item["owner"] == OwnerType.RESEARCH}
        if not researched:
            return {"dimension": dimension, "value": None, "insufficient_data_reason": "No researched profile field has a value yet"}
        points = sum(rules.STATUS_POINTS.get(item["status"], 0.3) for item in researched.values())
        by_status = {}
        for item in researched.values():
            by_status[item["status"]] = by_status.get(item["status"], 0) + 1
        rationale = (f"Average backing of {len(researched)} researched fields with a value: "
                     f"{', '.join(f'{n} {s}' for s, n in sorted(by_status.items()))}")
        claim_ids = sorted({pk for item in researched.values() for pk in item["claim_ids"]})
        return {"dimension": dimension, "value": _round(Decimal(str(points)) * 100 / len(researched)), "rationale": rationale,
                "evidence_claim_ids": claim_ids}

    @staticmethod
    def _overall(config: ScoringConfig, components: list[dict], basis: str = SYSTEM_BASIS) -> tuple[int | None, str | None, str]:
        weights = {dimension: Decimal(str(weight)) for dimension, weight in config.weights.items()}
        known = [c for c in components if c["value"] is not None and weights[c["dimension"]] > 0]
        unknown = [c["dimension"] for c in components if c["value"] is None]
        minimum = (config.minimum_data_rules or {}).get("minimum_known_dimensions", DEFAULT_MINIMUM_KNOWN)
        total = sum((weights[c["dimension"]] for c in known), Decimal(0))
        head = f"Scoring config v{config.version}. {basis}"
        if len(known) < minimum or total == 0:
            for c in components:
                c["weight_used"] = None
            return None, None, (f"{head} Only {len(known)} of {len(components)} dimensions have data; at least {minimum} are needed, "
                                f"so there is no overall score. No data: {', '.join(ScoreDimension(d).label for d in unknown) or 'none'}.")
        overall = _round(sum((Decimal(c["value"]) * weights[c["dimension"]] for c in known), Decimal(0)) / total)
        for c in components:
            c["weight_used"] = (weights[c["dimension"]] * 100 / total).quantize(Decimal("0.01")) if c in known else None
        thresholds = config.priority_thresholds or {}
        tier = None
        if isinstance(thresholds.get("HIGH"), (int, float)) and isinstance(thresholds.get("MEDIUM"), (int, float)):
            tier = PriorityTier.HIGH if overall >= thresholds["HIGH"] else PriorityTier.MEDIUM if overall >= thresholds["MEDIUM"] else PriorityTier.LOW
        ranked = sorted(known, key=lambda c: (-c["value"], c["dimension"]))
        top = ", ".join(f"{ScoreDimension(c['dimension']).label} {c['value']}" for c in ranked[:3])
        low = ", ".join(f"{ScoreDimension(c['dimension']).label} {c['value']}" for c in ranked[::-1][:3])
        return overall, tier, (f"{head} Overall {overall} from {len(known)} of {len(components)} dimensions with data (weights renormalised). "
                               f"Highest: {top}. Lowest: {low}. No data: {', '.join(ScoreDimension(d).label for d in unknown) or 'none'}.")
