"""The PRODUCT agent: what the company sells, from its own website."""

from tradepilot_apps.common.models import AgentType
from tradepilot_apps.research.agents.extraction import FieldSpec, SiteExtractionHandler
from tradepilot_apps.research.services.handlers import register


class ProductHandler(SiteExtractionHandler):
    agent_type = AgentType.PRODUCT
    label_prefix = "product"
    specs = (
        FieldSpec("product.primary_product_category", "the main kind of product it sells, in at most 6 words",
                  cues=("collection", "product", "we make", "we design", "we sell", "offers", "shop", "makes", "designs", "sells")),
        FieldSpec("product.product_categories", "the product categories or collections the pages list, as short names (at most 10)",
                  kind="list"),
    )


def register_product() -> None:
    register(ProductHandler())
