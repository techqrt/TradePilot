from django.urls import URLPattern, URLResolver, path

from tradepilot_apps.companies.controllers.company import CompanyViewController
from tradepilot_apps.companies.controllers.company_merge import CompanyMergeViewController
from tradepilot_apps.companies.controllers.contact import ContactViewController
from tradepilot_apps.companies.controllers.dashboard import DashboardViewController
from tradepilot_apps.companies.controllers.identity import IdentityViewController
from tradepilot_apps.companies.controllers.legal_entity import LegalEntityViewController
from tradepilot_apps.companies.controllers.pipeline import PipelineViewController
from tradepilot_apps.companies.controllers.provider_data import ProviderDataViewController
from tradepilot_apps.companies.controllers.resolution import ResolutionViewController
from tradepilot_apps.companies.controllers.search import SearchViewController
from tradepilot_apps.companies.controllers.workflow import WorkflowViewController

urlpatterns: list[URLPattern | URLResolver] = [
    path("company/create/", CompanyViewController.create, name="companies-company-create"),
    path("company/update/", CompanyViewController.update, name="companies-company-update"),
    path("company/delete/", CompanyViewController.delete, name="companies-company-delete"),
    path("company/restore/", CompanyViewController.restore, name="companies-company-restore"),
    path("company/merge_preview/", CompanyMergeViewController.preview, name="companies-company-merge-preview"),
    path("company/merge/", CompanyMergeViewController.merge, name="companies-company-merge"),
    path("company/get/", CompanyViewController.get, name="companies-company-get"),
    path("company/get_all/", CompanyViewController.get_all, name="companies-company-get-all"),
    path("company/identity/get/", IdentityViewController.get, name="companies-company-identity-get"),
    path("legal_entity/get/", LegalEntityViewController.get, name="companies-legal-entity-get"),
    path("legal_entity/data/get/", LegalEntityViewController.data, name="companies-legal-entity-data-get"),
    path("legal_entity/confirm/", ResolutionViewController.confirm, name="companies-legal-entity-confirm"),
    path("legal_entity/reject/", ResolutionViewController.reject, name="companies-legal-entity-reject"),
    path("legal_entity/lookup/", ResolutionViewController.lookup, name="companies-legal-entity-lookup"),
    path("resolution/get_all/", ResolutionViewController.get_all, name="companies-resolution-get-all"),
    path("alias/get_all/", ResolutionViewController.aliases, name="companies-alias-get-all"),
    path("relationship/get_all/", ResolutionViewController.relationships, name="companies-relationship-get-all"),
    path("provider_data/get/", ProviderDataViewController.get, name="companies-provider-data-get"),
    path("pipeline/get_all/", PipelineViewController.get_all, name="companies-pipeline-get-all"),
    path("pipeline/summary/get/", PipelineViewController.summary, name="companies-pipeline-summary-get"),
    path("dashboard/get/", DashboardViewController.get, name="companies-dashboard-get"),
    path("search/get/", SearchViewController.get, name="companies-search-get"),
    path("workflow/summary/get/", WorkflowViewController.get, name="companies-workflow-summary-get"),
    path("contact/create/", ContactViewController.create, name="companies-contact-create"),
    path("contact/update/", ContactViewController.update, name="companies-contact-update"),
    path("contact/verify/", ContactViewController.verify, name="companies-contact-verify"),
    path("contact/delete/", ContactViewController.delete, name="companies-contact-delete"),
    path("contact/get/", ContactViewController.get, name="companies-contact-get"),
    path("contact/get_all/", ContactViewController.get_all, name="companies-contact-get-all"),
]
