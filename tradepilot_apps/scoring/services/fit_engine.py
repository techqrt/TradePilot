from decimal import ROUND_HALF_UP, Decimal

from tradepilot_apps.common.countries import COUNTRY_CODES, country_code
from tradepilot_apps.common.exceptions import BusinessRuleError, NotFoundError
from tradepilot_apps.common.models import ComplianceStatus
from tradepilot_apps.companies.models import Company
from tradepilot_apps.evidence.models import ProfileField
from tradepilot_apps.scoring.models import FitConfig, FitCriterion, FitScore
from tradepilot_apps.tanshu.models import TanshuCapability, TanshuProfile

CATEGORY_KEYS = ("product.primary_product_category", "product.product_categories", "product.secondary_product_categories")
TYPE_KEY, BAND_KEY, PRICE_KEY = "company.business_type", "company.employee_band", "brand.price_positioning"
BASIS = "The fit score says how well the company matches what Tanshu wants; it is separate from the opportunity score."


def _round(number: Decimal) -> int:
    return int(number.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _texts(value) -> list[str]:
    items = value if isinstance(value, list) else [value]
    return [str(item).strip() for item in items if item is not None and str(item).strip()]


def _known(criterion: str, reason: str) -> dict:
    return {"criterion": criterion, "value": None, "insufficient_data_reason": reason}


def _result(criterion: str, matched: bool, rationale: str, claim_ids: list[int] | None = None) -> dict:
    return {"criterion": criterion, "value": 100 if matched else 0, "rationale": rationale, "evidence_claim_ids": claim_ids or []}


class FitEngine:
    """How well one company matches what Tanshu wants, under the ACTIVE fit config. Five yes/no criteria: country, product
    category, customer type, employee band, price position. A criterion is 100 when the company matches, 0 when it does not,
    and not known (never zero) when the company's value or Tanshu's wanted list is missing. The overall score is the
    weighted average of the known criteria with weights renormalised to 100, and stays empty below the config's minimum.
    Wanted countries, categories and customer types are read from Tanshu's own profile and capability list; nothing is
    invented. Values that rest only on a RESTRICTED source do not count. No model or network call."""

    @staticmethod
    def score_company(company_id: int, scored_by) -> FitScore:
        config = FitConfig.get_active()
        if config is None:
            raise BusinessRuleError("No fit config is ACTIVE; an ADMIN must approve one before a company can be fit-scored")
        company = Company.objects.filter(pk=company_id, is_active=True).first()
        if company is None:
            raise NotFoundError("Company not found")
        fields = FitEngine._fields(company_id)
        profile = TanshuProfile.objects.first()
        capabilities = list(TanshuCapability.objects.filter(is_active=True))
        components = [
            FitEngine._market(company, profile, capabilities),
            FitEngine._category(fields, capabilities),
            FitEngine._customer_type(fields, profile),
            FitEngine._size(fields, config),
            FitEngine._price(fields, config),
        ]
        overall, explanation = FitEngine._overall(config, components)
        return FitScore.record(
            company_id=company_id, fit_config_id=config.pk, scored_by=scored_by, components=components,
            overall_score=overall, explanation=explanation,
        )

    @staticmethod
    def _fields(company_id: int) -> dict[str, dict]:
        """key -> {value, status, claim_ids} for the fields the criteria read, with at least one non-restricted claim."""
        wanted = (*CATEGORY_KEYS, TYPE_KEY, BAND_KEY, PRICE_KEY)
        found = {}
        rows = ProfileField.objects.filter(company_id=company_id, field_definition__field_key__in=wanted)
        for field in rows.select_related("field_definition").prefetch_related("selected_claims__source"):
            claims = [c for c in field.selected_claims.all() if c.source is None or c.source.compliance_status != ComplianceStatus.RESTRICTED]
            if _texts(field.value) and claims:
                found[field.field_definition.field_key] = {
                    "value": _texts(field.value), "status": field.verification_status, "claim_ids": sorted(c.pk for c in claims),
                }
        return found

    @staticmethod
    def _market(company: Company, profile, capabilities) -> dict:
        names = [*(profile.target_markets if profile else []), *(m for c in capabilities for m in c.target_markets)]
        wanted = {code for name in _texts(names) for code in [country_code(name) or (name.upper() if name.upper() in COUNTRY_CODES.values() else None)] if code}
        if not wanted:
            return _known(FitCriterion.MARKET, "Tanshu has not entered target markets that name a known country")
        if not company.country_code:
            return _known(FitCriterion.MARKET, "The company's country is not known")
        matched = company.country_code in wanted
        return _result(FitCriterion.MARKET, matched, f"The company is in {company.country_code}; Tanshu's target countries are {', '.join(sorted(wanted))}")

    @staticmethod
    def _category(fields: dict[str, dict], capabilities) -> dict:
        from tradepilot_apps.research.agents.tanshu_fit import words_of

        if not capabilities:
            return _known(FitCriterion.CATEGORY, "Tanshu has not entered any product capabilities")
        present = [key for key in CATEGORY_KEYS if key in fields]
        if not present:
            return _known(FitCriterion.CATEGORY, "The company's product categories are not known")
        theirs = {key: words_of(" ".join(fields[key]["value"])) for key in present}
        claim_ids = sorted({pk for key in present for pk in fields[key]["claim_ids"]})
        for capability in capabilities:
            have = words_of(f"{capability.category} {capability.product_name} {capability.description}")
            shared = sorted({word for words in theirs.values() for word in words & have})
            if shared:
                return _result(FitCriterion.CATEGORY, True, f"Shares {', '.join(shared)} with Tanshu's {capability.product_name} ({capability.category})", claim_ids)
        listed = "; ".join(sorted({text for key in present for text in fields[key]["value"]}))
        return _result(FitCriterion.CATEGORY, False, f"No Tanshu capability shares a word with the company's categories ({listed})", claim_ids)

    @staticmethod
    def _customer_type(fields: dict[str, dict], profile) -> dict:
        from tradepilot_apps.research.agents.tanshu_fit import words_of

        wanted = _texts(profile.target_customer_types) if profile else []
        if not wanted:
            return _known(FitCriterion.CUSTOMER_TYPE, "Tanshu has not entered target customer types")
        if TYPE_KEY not in fields:
            return _known(FitCriterion.CUSTOMER_TYPE, "The company's business type is not known")
        theirs = words_of(" ".join(fields[TYPE_KEY]["value"]))
        shared = sorted({word for text in wanted for word in theirs & words_of(text)})
        shown = ", ".join(fields[TYPE_KEY]["value"])
        rationale = (f"Business type '{shown}' shares {', '.join(shared)} with Tanshu's target customer types" if shared
                     else f"Business type '{shown}' matches none of Tanshu's target customer types ({', '.join(wanted)})")
        return _result(FitCriterion.CUSTOMER_TYPE, bool(shared), rationale, fields[TYPE_KEY]["claim_ids"])

    @staticmethod
    def _size(fields: dict[str, dict], config: FitConfig) -> dict:
        if not config.wanted_bands:
            return _known(FitCriterion.SIZE, "The fit config names no wanted employee bands")
        if BAND_KEY not in fields:
            return _known(FitCriterion.SIZE, "The company's employee band is not known")
        band = fields[BAND_KEY]["value"][0]
        return _result(FitCriterion.SIZE, band in config.wanted_bands, f"Employee band {band}; wanted: {', '.join(config.wanted_bands)}", fields[BAND_KEY]["claim_ids"])

    @staticmethod
    def _price(fields: dict[str, dict], config: FitConfig) -> dict:
        if not config.wanted_price_positions:
            return _known(FitCriterion.PRICE, "The fit config names no wanted price positions")
        if PRICE_KEY not in fields:
            return _known(FitCriterion.PRICE, "The company's price positioning is not known")
        text = " ".join(fields[PRICE_KEY]["value"])
        hits = [wanted for wanted in config.wanted_price_positions if wanted.casefold() in text.casefold()]
        rationale = (f"Price positioning '{text}' contains {', '.join(hits)}" if hits
                     else f"Price positioning '{text}' contains none of: {', '.join(config.wanted_price_positions)}")
        return _result(FitCriterion.PRICE, bool(hits), rationale, fields[PRICE_KEY]["claim_ids"])

    @staticmethod
    def _overall(config: FitConfig, components: list[dict]) -> tuple[int | None, str]:
        weights = {criterion: Decimal(str(weight)) for criterion, weight in config.weights.items()}
        known = [c for c in components if c["value"] is not None and weights[c["criterion"]] > 0]
        unknown = [FitCriterion(c["criterion"]).label for c in components if c["value"] is None]
        total = sum((weights[c["criterion"]] for c in known), Decimal(0))
        head = f"Fit config v{config.version}. {BASIS}"
        if len(known) < config.minimum_known_criteria or total == 0:
            return None, (f"{head} Only {len(known)} of {len(components)} criteria are known; at least {config.minimum_known_criteria} "
                          f"are needed, so there is no fit score. Not known: {', '.join(unknown) or 'none'}.")
        overall = _round(sum((Decimal(c["value"]) * weights[c["criterion"]] for c in known), Decimal(0)) / total)
        for c in known:
            c["weight_used"] = (weights[c["criterion"]] * 100 / total).quantize(Decimal("0.01"))
        matched = [FitCriterion(c["criterion"]).label for c in known if c["value"] == 100]
        missed = [FitCriterion(c["criterion"]).label for c in known if c["value"] == 0]
        return overall, (f"{head} Fit {overall} from {len(known)} of {len(components)} known criteria (weights renormalised). "
                         f"Matches: {', '.join(matched) or 'none'}. Does not match: {', '.join(missed) or 'none'}. "
                         f"Not known: {', '.join(unknown) or 'none'}.")
