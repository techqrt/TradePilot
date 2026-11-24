"""The COMPANY agent: where the company is based, what kind of business it is, and its own online presence, from its own website."""

from tradepilot_apps.common.models import AgentType
from tradepilot_apps.research.agents.extraction import FieldSpec, SiteExtractionHandler
from tradepilot_apps.research.agents.headquarters import find_headquarters
from tradepilot_apps.research.agents.links import find_linkedin_company, find_online_store
from tradepilot_apps.research.services.handlers import register

LOCATION_CUES = ("head office", "headquarter", "based in", "based at", "located", "our office", "main office", "offices in",
                 "office in", "studio in", "our studio", "registered office", "registered address")
FIELD_LINKEDIN = "digital.company_linkedin_page"
FIELD_STORE = "digital.online_store_url"


class CompanyHandler(SiteExtractionHandler):
    agent_type = AgentType.COMPANY
    label_prefix = "company"
    specs = (
        FieldSpec("company.corporate_office_address", "the postal address of the company's head office or main office, as written"),
        FieldSpec("company.city", "the city of the head office (not a shipping or warehouse location)", cues=LOCATION_CUES),
        FieldSpec("company.state_province", "the state or province of the head office (not a shipping or warehouse location)", cues=LOCATION_CUES),
        FieldSpec("company.business_type", "what kind of business it is in at most 8 words (for example brand, manufacturer, "
                                           "wholesaler, retailer, distributor), only if the pages say so",
                  cues=("brand", "manufactur", "wholesal", "retail", "distribut", "designer", "maker", "supplier", "studio", "producer")),
    )
    link_keys = (FIELD_LINKEDIN, FIELD_STORE)

    def from_links(self, context, company, domain, pages, definitions, writer) -> None:
        if pages:
            linkedin = find_linkedin_company(pages)
            if linkedin:
                url, page = linkedin
                writer.claim(definitions[FIELD_LINKEDIN], FIELD_LINKEDIN, url, page, f"link on the page: {url}", by_model=False)
            store = find_online_store(pages, domain)
            if store:
                url, page = store
                writer.claim(definitions[FIELD_STORE], FIELD_STORE, url, page, f"link on the page: {url}", by_model=False)
        # What the company's own pages did not say (head office city, state, address, country, LinkedIn): one cited search.
        find_headquarters(context, company, writer, domain)


def register_company() -> None:
    register(CompanyHandler())
