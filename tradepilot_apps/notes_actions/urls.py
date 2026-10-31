from django.urls import URLPattern, URLResolver, path

from tradepilot_apps.notes_actions.controllers.note import NoteViewController

urlpatterns: list[URLPattern | URLResolver] = [
    path("note/create/", NoteViewController.create, name="notes-note-create"),
    path("note/update/", NoteViewController.update, name="notes-note-update"),
    path("note/delete/", NoteViewController.delete, name="notes-note-delete"),
    path("note/get/", NoteViewController.get, name="notes-note-get"),
    path("note/get_all/", NoteViewController.get_all, name="notes-note-get-all"),
]
