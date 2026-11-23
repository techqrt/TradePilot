"""The SOURCING agent: where and how the company's products are made, from its own website. A website seldom says; what it does not
say stays a gap (trade records need a licensed provider and are not read here)."""

from tradepilot_apps.common.countries import country_code
from tradepilot_apps.common.models import AgentType
from tradepilot_apps.research.agents.extraction import FieldSpec, SiteExtractionHandler
from tradepilot_apps.research.services.handlers import register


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


def register_sourcing() -> None:
    register(SourcingHandler())
