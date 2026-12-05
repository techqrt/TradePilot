from django.urls import URLPattern, URLResolver, path

from tradepilot_apps.intake.controllers.import_batch import ImportViewController

urlpatterns: list[URLPattern | URLResolver] = [
    path("import/create/", ImportViewController.create, name="intake-import-create"),
    path("import/update_mapping/", ImportViewController.update_mapping, name="intake-import-update-mapping"),
    path("import/run/", ImportViewController.run, name="intake-import-run"),
    path("import/delete/", ImportViewController.delete, name="intake-import-delete"),
    path("import/get/", ImportViewController.get, name="intake-import-get"),
    path("import/get_all/", ImportViewController.get_all, name="intake-import-get-all"),
    path("import/row/get_all/", ImportViewController.get_all_rows, name="intake-import-row-get-all"),
]
