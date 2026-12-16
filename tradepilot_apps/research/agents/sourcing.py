"""The SOURCING agent: where and how the company's products are made, from its own website. A website seldom says; what it does not
say stays a gap (trade records need a licensed provider and are not read here)."""

import re

from tradepilot_apps.common.countries import country_code
from tradepilot_apps.common.models import AgentType
from tradepilot_apps.research.agents.extraction import FieldSpec, SiteExtractionHandler
from tradepilot_apps.research.agents.quality import split_items
from tradepilot_apps.research.agents.search_profile import ProfileQuestion, Slot, find_profile
from tradepilot_apps.research.services.handlers import register


def split_countries(text: str) -> list[str]:
    """'China and India' is two countries; a name that holds 'and' itself ('Trinidad and Tobago') stays whole."""
    return [part for item in split_items(text)
            for part in ([item] if country_code(item) else re.split(r"\s+(?:and|&)\s+", item))]


SOURCING_QUESTION = ProfileQuestion(
    label="sourcing.find_profile",
    prompt=lambda facts: (
        f"Where and how does {facts.as_subject()} make its products? Answer as a bulleted list; start each bullet with `Made in:` (the "
        "country or countries where it manufactures or sources its products), `Production:` (whether it makes its own products, uses "
        "contract manufacturers or imports them, at most 10 words) or `Certifications:` (certifications or standards it holds, such as "
        "ISO 9001 or OEKO-TEX, separated by commas)."
    ),
    slots=(Slot("made in", "sourcing.sourcing_countries", max_words=4, many=True, transform=lambda name: country_code(name), split=split_countries),
           Slot("production", "sourcing.current_supplier_type", max_words=10),
           Slot("certifications", "sourcing.certifications_compliance_requirements", max_words=5, many=True)),
)


SIGNAL_QUESTION = ProfileQuestion(
    label="sourcing.find_signals",
    prompt=lambda facts: (
        f"Has {facts.as_subject()} recently changed or announced anything about its suppliers, factories or sourcing? Answer as a bulleted "
        "list; start each bullet with `Sourcing news:` (a recent announcement about suppliers, factories or sourcing countries, one short "
        "sentence) or `Supplier change:` (a change of supplier or a search for new suppliers, one short sentence). Leave a bullet out when "
        "nothing is public."
    ),
    slots=(Slot("sourcing news", "trade.recent_sourcing_signals", max_words=30), Slot("supplier change", "sourcing.supplier_switching_signal", max_words=30)),
)


class SourcingHandler(SiteExtractionHandler):
    agent_type = AgentType.SOURCING
    label_prefix = "sourcing"
    specs = (
        FieldSpec("sourcing.sourcing_countries", "the countries where it says its products are made, sourced or imported from "
                  "(country names as written)", kind="list", transform=lambda name: country_code(name),
                  cues=("made in", "manufactured in", "produced in", "sourced from", "sourced in", "factory in", "factories in",
                        "imported from", "handcrafted in", "crafted in", "manufactured by", "produced by")),
        FieldSpec("sourcing.current_supplier_type", "whether it says it manufactures its own products, uses contract manufacturers or "
                  "imports them, in at most 10 words",
                  cues=("manufactur", "factory", "import", "supplier", "made by", "produced by", "we make", "handmade", "in-house",
                        "in house", "contract")),
        FieldSpec("sourcing.certifications_compliance_requirements", "certifications or standards it names (for example ISO 9001, "
                  "OEKO-TEX, FDA, BPA free), as short names (at most 10)", kind="list",
                  cues=("certif", "iso", "oeko", "fda", "compliant", "complies", "approved", "tested", "standard", "bpa")),
    )

    def from_links(self, context, company, domain, pages, definitions, writer) -> None:
        find_profile(context, company, writer, SOURCING_QUESTION, domain)  # what the site did not say, from a cited search
        find_profile(context, company, writer, SIGNAL_QUESTION, domain)  # keywords 'suppliers', 'factories', 'sourcing'


def register_sourcing() -> None:
    register(SourcingHandler())
