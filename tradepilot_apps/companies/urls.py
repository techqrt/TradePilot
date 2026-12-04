from django.urls import URLPattern, URLResolver, path

from tradepilot_apps.companies.controllers.company import CompanyViewController
from tradepilot_apps.companies.controllers.contact import ContactViewController
from tradepilot_apps.companies.controllers.legal_entity import LegalEntityViewController
from tradepilot_apps.companies.controllers.pipeline import PipelineViewController
from tradepilot_apps.companies.controllers.provider_data import ProviderDataViewController

urlpatterns: list[URLPattern | URLResolver] = [
    path("company/create/", CompanyViewController.create, name="companies-company-create"),
    path("company/update/", CompanyViewController.update, name="companies-company-update"),
    path("company/delete/", CompanyViewController.delete, name="companies-company-delete"),
    path("company/restore/", CompanyViewController.restore, name="companies-company-restore"),
    path("company/get/", CompanyViewController.get, name="companies-company-get"),
    path("company/get_all/", CompanyViewController.get_all, name="companies-company-get-all"),
    path("legal_entity/get/", LegalEntityViewController.get, name="companies-legal-entity-get"),
    path("legal_entity/data/get/", LegalEntityViewController.data, name="companies-legal-entity-data-get"),
    path("provider_data/get/", ProviderDataViewController.get, name="companies-provider-data-get"),
    path("pipeline/get_all/", PipelineViewController.get_all, name="companies-pipeline-get-all"),
    path("pipeline/summary/get/", PipelineViewController.summary, name="companies-pipeline-summary-get"),
    path("contact/create/", ContactViewController.create, name="companies-contact-create"),
    path("contact/update/", ContactViewController.update, name="companies-contact-update"),
    path("contact/delete/", ContactViewController.delete, name="companies-contact-delete"),
    path("contact/get/", ContactViewController.get, name="companies-contact-get"),
    path("contact/get_all/", ContactViewController.get_all, name="companies-contact-get-all"),
]
