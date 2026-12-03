from tradepilot_apps.common.exceptions import NotFoundError
from tradepilot_apps.companies.models import Company, CompanyProviderRecord


class ProviderDataRead:
    @staticmethod
    def for_company(company_id: int) -> dict:
        if Company.get_active(company_id) is None:
            raise NotFoundError("Company not found")
        rows = CompanyProviderRecord.objects.filter(company_id=company_id).order_by("provider_code", "dataset")
        return {"companyId": company_id, "records": [
            {"provider": row.provider_code, "dataset": row.dataset, "fetchedAt": row.updated_at, "payload": row.payload} for row in rows]}
