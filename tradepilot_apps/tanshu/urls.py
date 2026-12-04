from django.urls import URLPattern, URLResolver, path

from tradepilot_apps.tanshu.controllers.capability import CapabilityViewController
from tradepilot_apps.tanshu.controllers.profile import ProfileViewController

urlpatterns: list[URLPattern | URLResolver] = [
    path("capability/create/", CapabilityViewController.create, name="tanshu-capability-create"),
    path("capability/update/", CapabilityViewController.update, name="tanshu-capability-update"),
    path("capability/delete/", CapabilityViewController.delete, name="tanshu-capability-delete"),
    path("capability/get/", CapabilityViewController.get, name="tanshu-capability-get"),
    path("capability/get_all/", CapabilityViewController.get_all, name="tanshu-capability-get-all"),
    path("profile/get/", ProfileViewController.get, name="tanshu-profile-get"),
    path("profile/update/", ProfileViewController.update, name="tanshu-profile-update"),
]
