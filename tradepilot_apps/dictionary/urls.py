from django.urls import URLPattern, URLResolver, path

from tradepilot_apps.dictionary.controllers.field import FieldViewController

urlpatterns: list[URLPattern | URLResolver] = [
    path("field/get/", FieldViewController.get, name="dictionary-field-get"),
    path("field/get_all/", FieldViewController.get_all, name="dictionary-field-get-all"),
]
