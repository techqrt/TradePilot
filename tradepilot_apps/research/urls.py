from django.urls import URLPattern, URLResolver, path

from tradepilot_apps.research.controllers.company_overview import CompanyOverviewViewController
from tradepilot_apps.research.controllers.gap import GapViewController
from tradepilot_apps.research.controllers.run import RunViewController
from tradepilot_apps.research.controllers.source import SourceViewController

urlpatterns: list[URLPattern | URLResolver] = [
    path("gap/get_all/", GapViewController.get_all, name="research-gap-get-all"),
    path("source/get_all/", SourceViewController.get_all, name="research-source-get-all"),
    path("brief/get/", CompanyOverviewViewController.brief, name="research-brief-get"),
    path("coverage/get/", CompanyOverviewViewController.coverage, name="research-coverage-get"),
    path("run/create/", RunViewController.create, name="research-run-create"),
    path("run/get/", RunViewController.get, name="research-run-get"),
    path("run/get_all/", RunViewController.get_all, name="research-run-get-all"),
    path("run/cancel/", RunViewController.cancel, name="research-run-cancel"),
]
