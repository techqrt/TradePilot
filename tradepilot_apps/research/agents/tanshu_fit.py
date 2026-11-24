"""The TANSHU_FIT agent: what Tanshu could offer the company, by comparing the company's product categories (claims already found)
with Tanshu's own capability list. No model and no search: shared words only, so every recommendation can be explained. Always INFERRED,
always a recommendation, never a score or buyer intent. With no capability rows entered, nothing is invented and nothing is stored."""

import logging
import re

from tradepilot_apps.common.models import AgentType, ComplianceStatus
from tradepilot_apps.companies.models import Company
from tradepilot_apps.evidence.models import EvidenceClaim
from tradepilot_apps.research.services.handlers import StepContext, StepHandler, StepResult, register
from tradepilot_apps.scoring.models import OpportunityKind, ProductOpportunity
from tradepilot_apps.tanshu.models import TanshuCapability

logger = logging.getLogger(__name__)

PRODUCT_FIELDS = ("product.primary_product_category", "product.product_categories")
GENERATED_BY = "research:tanshu_fit"
MAX_TOP = 3
MAX_WHITE_SPACE = 3
STOP_WORDS = {"with", "that", "this", "from", "your", "and", "the", "for", "products", "product", "accessories", "items", "other", "more",
              # audience and menu labels that a home page lists beside real categories
              "women", "kids", "girls", "boys", "baby", "gift", "guide", "sale", "shop", "used", "activism", "collection", "arrivals"}


def words_of(text: str) -> set[str]:
    """Lower-case words of four letters or more, a trailing plural `s` removed, common filler dropped."""
    found = {word[:-1] if word.endswith("s") and len(word) > 4 else word for word in re.findall(r"[a-z]{4,}", (text or "").casefold())}
    return found - STOP_WORDS


def _term(value) -> str:
    return " ".join(str(item) for item in value) if isinstance(value, list) else str(value or "")


class TanshuFitHandler(StepHandler):
    agent_type = AgentType.TANSHU_FIT

    def run(self, context: StepContext) -> StepResult:
        company = Company.objects.get(pk=context.company_id)
        capabilities = list(TanshuCapability.objects.filter(is_active=True))
        claims = list(EvidenceClaim.objects.filter(company=company, field_definition__field_key__in=PRODUCT_FIELDS, superseded_by__isnull=True)
                      .exclude(source__compliance_status=ComplianceStatus.RESTRICTED).exclude(value__isnull=True))
        if not capabilities or not claims:
            logger.info("Tanshu fit skipped: company_id=%s capabilities=%s product_claims=%s", company.pk, len(capabilities), len(claims))
            return StepResult(added_evidence=False)
        if ProductOpportunity.objects.filter(company=company, research_run=context.run).exists():
            return StepResult(added_evidence=False)  # a retried step must not store the recommendations twice
        terms = [(claim, _term(claim.value), words_of(_term(claim.value))) for claim in claims]
        scored = []
        for capability in capabilities:
            have = words_of(f"{capability.category} {capability.product_name} {capability.description}")
            hits = [(claim, text, words & have) for claim, text, words in terms if words & have]
            if hits:
                scored.append((sum(len(shared) for *_, shared in hits), capability, hits))
        scored.sort(key=lambda row: (-row[0], row[1].pk))
        for rank, (_, capability, hits) in enumerate(scored[:MAX_TOP], start=1):
            matched = "; ".join(f'"{text}" ({", ".join(sorted(shared))})' for _, text, shared in hits[:3])
            row = ProductOpportunity.objects.create(
                company=company, capability=capability, opportunity_kind=OpportunityKind.TOP_OPPORTUNITY, rank=rank,
                title=f"{capability.product_name} ({capability.category})"[:255], generated_by=GENERATED_BY, research_run=context.run,
                rationale=f"The company lists {matched}. Tanshu makes {capability.product_name} in the category {capability.category}. "
                          "This is a recommendation from shared words, not a sign that the company wants it.",
            )
            row.evidence_claims.set({claim for claim, *_ in hits})
        covered = {claim.pk for _, _, hits in scored for claim, *_ in hits}
        gaps = 0
        for claim, text, words in terms:
            if claim.pk in covered or gaps >= MAX_WHITE_SPACE or not words:
                continue
            row = ProductOpportunity.objects.create(
                company=company, opportunity_kind=OpportunityKind.WHITE_SPACE, title=f'No Tanshu capability for "{text}"'[:255],
                generated_by=GENERATED_BY, research_run=context.run,
                rationale=f'The company lists "{text}" and no capability entered for Tanshu shares a word with it.',
                gap_description=f'Either Tanshu cannot supply "{text}", or the capability list does not describe it yet.',
            )
            row.evidence_claims.set([claim])
            gaps += 1
        logger.info("Tanshu fit done: company_id=%s top=%s white_space=%s", company.pk, min(len(scored), MAX_TOP), gaps)
        return StepResult(added_evidence=False)  # recommendations are not evidence about the company


def register_tanshu_fit() -> None:
    register(TanshuFitHandler())
