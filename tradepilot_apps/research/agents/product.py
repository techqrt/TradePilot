"""The PRODUCT agent: what the company sells, from its own website."""

import re

from tradepilot_apps.common.models import AgentType
from tradepilot_apps.research.agents.extraction import FieldSpec, SiteExtractionHandler
from tradepilot_apps.research.agents.quality import single_category
from tradepilot_apps.research.agents.search_profile import ProfileQuestion, Slot, find_profile
from tradepilot_apps.research.services.handlers import register


# Words of website menus that name a customer group or a page, not a kind of product. An item made only of these is dropped
# (real run, 2026-11-24: "Women's", "Men's", "Kids'", "Gift Guide", "Activism", "Sports" were stored as product categories).
# "Food & Beer", "Packs & Gear" and "Used Clothing" are kept: each holds a word that names a product.
MENU_WORDS = {"women", "womens", "woman", "men", "mens", "man", "kids", "kid", "boys", "boy", "girls", "girl", "baby", "babies", "toddler",
              "toddlers", "youth", "unisex", "gift", "gifts", "guide", "guides", "sale", "sales", "shop", "new", "arrivals", "activism",
              "sport", "sports", "collection", "collections", "all", "featured", "home", "stories", "story", "about", "the", "and", "for",
              "only", "cat", "cats", "dog", "dogs", "pet", "pets"}  # who it is for (real run, 2026-12-18: "Cats Only")


def product_category(raw: str) -> str | None:
    """The item, or None when every word of it is a customer group or menu word."""
    words = re.findall(r"[a-z]+", raw.casefold().replace("'", ""))
    return raw if any(word not in MENU_WORDS for word in words) else None


PRODUCT_QUESTION = ProfileQuestion(
    label="product.find_profile",
    prompt=lambda facts: (
        f"What does {facts.as_subject()} make or sell? Answer as a bulleted list; start with one `Main product:` bullet (the main kind of "
        "product, at most 6 words), then one `Product category:` bullet for each category (at most 10)."
    ),
    slots=(Slot("main product", "product.primary_product_category", max_words=6, transform=single_category),
           Slot("product category", "product.product_categories", max_words=5, many=True, transform=lambda value: product_category(value))),
)


MORE_PRODUCT_QUESTION = ProfileQuestion(
    label="product.find_more",
    prompt=lambda facts: (
        f"Besides its main product, what else does {facts.as_subject()} sell, and is its business seasonal? Answer as a bulleted list; "
        "start each bullet with `Also sells:` (one other product category per bullet) or `Seasonality:` (when its sales peak, one short sentence)."
    ),
    slots=(Slot("also sells", "product.secondary_product_categories", max_words=5, many=True, transform=lambda value: product_category(value)),
           Slot("seasonality", "product.seasonality", max_words=40)),
)


class ProductHandler(SiteExtractionHandler):
    agent_type = AgentType.PRODUCT
    label_prefix = "product"
    specs = (
        FieldSpec("product.primary_product_category", "the one main kind of product it sells, not a list, in at most 6 words", transform=single_category,
                  cues=("collection", "product", "we make", "we design", "we sell", "offers", "shop", "makes", "designs", "sells")),
        FieldSpec("product.product_categories", "the product categories or collections the pages list, as short names (at most 10)",
                  kind="list", transform=product_category),
    )


    def from_links(self, context, company, domain, pages, definitions, writer) -> None:
        find_profile(context, company, writer, PRODUCT_QUESTION, domain)  # what the site did not say, from a cited search
        find_profile(context, company, writer, MORE_PRODUCT_QUESTION, domain)


def register_product() -> None:
    register(ProductHandler())
