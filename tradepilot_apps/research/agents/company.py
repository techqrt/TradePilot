"""The COMPANY agent: where the company is based, what kind of business it is, and its own online presence, from its own website."""

from tradepilot_apps.common.models import AgentType
from tradepilot_apps.research.agents.extraction import FieldSpec, SiteExtractionHandler
from tradepilot_apps.research.agents.headquarters import find_headquarters
from tradepilot_apps.research.agents.links import find_linkedin_company, find_online_store
from tradepilot_apps.research.agents.search_profile import ProfileQuestion, Slot, find_profile
from tradepilot_apps.research.agents.size_band import F_EMPLOYEE_BAND, employee_band
from tradepilot_apps.research.services.handlers import register

LOCATION_CUES = ("head office", "headquarter", "based in", "based at", "located", "our office", "main office", "offices in",
                 "office in", "studio in", "our studio", "registered office", "registered address")
FIELD_LINKEDIN = "digital.company_linkedin_page"
FIELD_STORE = "digital.online_store_url"


COMPANY_QUESTION = ProfileQuestion(
    label="company.find_profile",
    prompt=lambda facts: (
        f"What kind of business is {facts.as_subject()}? Answer as a bulleted list; start each bullet with `Business type:` (for example "
        "brand, manufacturer, exporter, wholesaler, retailer; at most 8 words) or `Online store:` (the address of its own online shop, "
        "if it has one)."
    ),
    slots=(Slot("business type", "company.business_type", max_words=8), Slot("online store", FIELD_STORE, url=True)),
)


FACTS_QUESTION = ProfileQuestion(
    label="company.find_facts",
    prompt=lambda facts: (
        f"How big is {facts.as_subject()}? Search for its number of employees, annual revenue and whether it is still operating. Answer as a "
        "bulleted list; start each bullet with `Employees:` (a number or range), `Revenue:` (an amount with its year, if known) or `Status:` "
        "(active, public, private, acquired or closed)."
    ),
    slots=(Slot("employees", "company.estimated_company_size", max_words=6, also=(F_EMPLOYEE_BAND, employee_band)), Slot("revenue", "company.estimated_annual_revenue", max_words=10),
           Slot("status", "company.status", max_words=4)),
)


LINKEDIN_QUESTION = ProfileQuestion(
    label="company.find_linkedin",
    prompt=lambda facts: f"What is the LinkedIn company page address of {facts.as_subject()}? Answer with one bullet that starts with `LinkedIn:` followed by the address.",
    slots=(Slot("linkedin", FIELD_LINKEDIN, url=True, hosts=("linkedin.com",), path_part="/company/"),),
)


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
        find_profile(context, company, writer, COMPANY_QUESTION, domain)  # business type and online store, when the site did not say
        find_profile(context, company, writer, LINKEDIN_QUESTION, domain)  # keyword 'LinkedIn'
        find_profile(context, company, writer, FACTS_QUESTION, domain)  # size, revenue, status: keywords 'employees', 'revenue'


def register_company() -> None:
    register(CompanyHandler())
