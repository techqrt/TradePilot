"""The BUSINESS_MODEL agent: how the company makes money and how its products reach customers, from its own website. These
fields want three independent source categories before they can be VERIFIED; a company's own site is one category, so everything
written here stays UNVERIFIED until other sources agree."""

from tradepilot_apps.common.models import AgentType
from tradepilot_apps.research.agents.extraction import FieldSpec, SiteExtractionHandler
from tradepilot_apps.research.services.handlers import register


class BusinessModelHandler(SiteExtractionHandler):
    agent_type = AgentType.BUSINESS_MODEL
    label_prefix = "business_model"
    specs = (
        FieldSpec("company.business_model", "how the company makes money, in at most 12 words (for example sells its own brand "
                                            "through retailers; sells direct online; wholesale to retailers)",
                  cues=("sell", "wholesale", "retail", "direct", "online", "distribut", "manufactur", "subscription", "licens", "export")),
        FieldSpec("channels.distribution_model", "how its products reach customers, in at most 12 words (direct, own online store, "
                                                 "wholesale, retailers, distributors)",
                  cues=("retail", "wholesale", "distribut", "direct", "online", "stores", "dealer", "stockist", "ship")),
        FieldSpec("brand.private_label_own_brand", "whether it sells its own brand, private label products for others, or both, "
                                                   "in at most 10 words",
                  cues=("own brand", "private label", "our brand", "white label", "own label", "our label")),
    )


def register_business_model() -> None:
    register(BusinessModelHandler())
