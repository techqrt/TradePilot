from django.urls import URLPattern, URLResolver, path

from tradepilot_apps.evidence.controllers.claim import ClaimViewController
from tradepilot_apps.evidence.controllers.conflict import ConflictViewController
from tradepilot_apps.evidence.controllers.profile import ProfileViewController

# Mounted at the root of api/v1/, so these are profile/get/ and evidence/...
urlpatterns: list[URLPattern | URLResolver] = [
    path("profile/get/", ProfileViewController.get, name="evidence-profile-get"),
    path("evidence/claim/get/", ClaimViewController.get, name="evidence-claim-get"),
    path("evidence/claim/get_all/", ClaimViewController.get_all, name="evidence-claim-get-all"),
    path("evidence/conflict/get_all/", ConflictViewController.get_all, name="evidence-conflict-get-all"),
    path("evidence/conflict/resolve/", ConflictViewController.resolve, name="evidence-conflict-resolve"),
]
