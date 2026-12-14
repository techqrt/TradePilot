"""The BUSINESS_MODEL agent: how the company makes money and how its products reach customers, from its own website. These
fields want three independent source categories before they can be VERIFIED; a company's own site is one category, so everything
written here stays UNVERIFIED until other sources agree."""

from tradepilot_apps.common.models import AgentType
from tradepilot_apps.research.agents.extraction import FieldSpec, SiteExtractionHandler
from tradepilot_apps.research.agents.search_profile import ProfileQuestion, Slot, find_profile
from tradepilot_apps.research.services.handlers import register


MODEL_QUESTION = ProfileQuestion(
    label="business_model.find_profile",
    prompt=lambda facts: (
        f"How does {facts.as_subject()} run its business? Answer as a bulleted list; start each bullet with `Business model:` (one short "
        "sentence), `Distribution:` (how it sells: directly, through retailers, on marketplaces, by export) or `Own brand:` (whether it "
        "sells under its own brand or makes products for other brands)."
    ),
    slots=(Slot("business model", "company.business_model", max_words=25), Slot("distribution", "channels.distribution_model", max_words=25),
           Slot("own brand", "brand.private_label_own_brand", max_words=20)),
)


BRAND_QUESTION = ProfileQuestion(
    label="business_model.find_brand",
    prompt=lambda facts: (
        f"How does {facts.as_subject()} position its brand? Answer as a bulleted list; start each bullet with `Customers:` (who it sells to), "
        "`Price:` (budget, mid-range, premium or luxury), `Positioning:` (what sets its products apart, one short sentence) or "
        "`Sustainability:` (its environmental or ethical claims, one short sentence)."
    ),
    slots=(Slot("customers", "brand.target_customer_segment", max_words=15), Slot("price", "brand.price_positioning", max_words=8),
           Slot("positioning", "brand.product_positioning", max_words=25), Slot("sustainability", "brand.sustainability_positioning", max_words=25)),
)

CHANNELS_QUESTION = ProfileQuestion(
    label="business_model.find_channels",
    prompt=lambda facts: (
        f"Where does {facts.as_subject()} sell and which countries does it ship to? Answer as a bulleted list; start each bullet with "
        "`E-commerce:` (whether it sells online, one short sentence), `Sales channel:` (one channel per bullet: own website, retail stores, "
        "wholesale, marketplaces) or `Ships to:` (every country or region it ships to, one per bullet; write `Worldwide` if it says so)."
    ),
    slots=(Slot("e-commerce", "channels.e_commerce_presence", max_words=15),
           Slot("sales channel", "channels.major_sales_channels", max_words=5, many=True), Slot("ships to", "geo.countries_served", max_words=4, many=True)),
)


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


    def from_links(self, context, company, domain, pages, definitions, writer) -> None:
        find_profile(context, company, writer, MODEL_QUESTION, domain)  # what the site did not say, from a cited search
        find_profile(context, company, writer, BRAND_QUESTION, domain)
        find_profile(context, company, writer, CHANNELS_QUESTION, domain)


def register_business_model() -> None:
    register(BusinessModelHandler())
