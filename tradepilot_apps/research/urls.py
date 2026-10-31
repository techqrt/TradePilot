from django.urls import URLPattern, URLResolver, path

from tradepilot_apps.research.controllers.gap import GapViewController

urlpatterns: list[URLPattern | URLResolver] = [
    path("gap/get_all/", GapViewController.get_all, name="research-gap-get-all"),
]
