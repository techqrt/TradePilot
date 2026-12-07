from django.db.models import Q
from django.db.models.functions import Lower

from tradepilot_apps.companies.models import Company, Contact
from tradepilot_apps.companies.utils import CompanyUtils, ContactUtils

COMPANY_COLUMNS = ["companyId", "displayName", "primaryDomain", "countryCode"]
CONTACT_COLUMNS = ["contactId", "fullName", "jobTitle", "email", "companyId", "companyName"]


class GlobalSearch:
    """One search box over companies and contacts. Read-only; each group is cut to `limit` rows and says how many matched in all.

    Companies match on name, domain and aliases (the company list's rule); contacts on name, email and job title, any letter case.
    Deactivated companies and the contacts of deactivated companies are never found. The term can be a person's name or email: it
    is not logged here."""

    @staticmethod
    def find(term: str, limit: int) -> dict:
        companies = Company.objects.filter(is_active=True).filter(Company._search_condition(term)).distinct()
        contacts = Contact.objects.filter(is_active=True, company__is_active=True).filter(
            Q(full_name__icontains=term) | Q(email__icontains=term) | Q(job_title__icontains=term)
        )
        return {
            "companies": GlobalSearch._group(companies, Lower("display_name"), CompanyUtils(COMPANY_COLUMNS), limit),
            "contacts": GlobalSearch._group(contacts, Lower("full_name"), ContactUtils(CONTACT_COLUMNS), limit),
        }

    @staticmethod
    def _group(rows, order, mapper, limit: int) -> dict:
        page = rows.order_by(order, "pk")[:limit].values(*mapper.db_columns)
        return {"totalCount": rows.count(), "items": mapper.mapper(list(page))}
