from django.urls import URLPattern, URLResolver, path

from tradepilot_apps.research.controllers.gap import GapViewController
from tradepilot_apps.research.controllers.run import RunViewController

urlpatterns: list[URLPattern | URLResolver] = [
    path("gap/get_all/", GapViewController.get_all, name="research-gap-get-all"),
    path("run/create/", RunViewController.create, name="research-run-create"),
    path("run/get/", RunViewController.get, name="research-run-get"),
    path("run/get_all/", RunViewController.get_all, name="research-run-get-all"),
    path("run/cancel/", RunViewController.cancel, name="research-run-cancel"),
]
