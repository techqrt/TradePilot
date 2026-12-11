from django.urls import URLPattern, URLResolver, path

from tradepilot_apps.notes_actions.controllers.action import ActionViewController
from tradepilot_apps.notes_actions.controllers.engagement import EngagementViewController
from tradepilot_apps.notes_actions.controllers.note import NoteViewController
from tradepilot_apps.notes_actions.controllers.suggestion import SuggestionViewController
from tradepilot_apps.notes_actions.controllers.timeline import TimelineViewController

urlpatterns: list[URLPattern | URLResolver] = [
    path("note/create/", NoteViewController.create, name="notes-note-create"),
    path("note/update/", NoteViewController.update, name="notes-note-update"),
    path("note/delete/", NoteViewController.delete, name="notes-note-delete"),
    path("note/get/", NoteViewController.get, name="notes-note-get"),
    path("note/get_all/", NoteViewController.get_all, name="notes-note-get-all"),
    path("action/create/", ActionViewController.create, name="notes-action-create"),
    path("action/update/", ActionViewController.update, name="notes-action-update"),
    path("action/update_status/", ActionViewController.update_status, name="notes-action-update-status"),
    path("action/send/", ActionViewController.send, name="notes-action-send"),
    path("action/delete/", ActionViewController.delete, name="notes-action-delete"),
    path("action/get/", ActionViewController.get, name="notes-action-get"),
    path("action/get_all/", ActionViewController.get_all, name="notes-action-get-all"),
    path("action/count/", ActionViewController.count, name="notes-action-count"),
    path("suggestion/get/", SuggestionViewController.get, name="notes-suggestion-get"),
    path("suggestion/get_all/", SuggestionViewController.get_all, name="notes-suggestion-get-all"),
    path("suggestion/accept/", SuggestionViewController.accept, name="notes-suggestion-accept"),
    path("suggestion/dismiss/", SuggestionViewController.dismiss, name="notes-suggestion-dismiss"),
    path("timeline/get_all/", TimelineViewController.get_all, name="notes-timeline-get-all"),
    path("engagement/get/", EngagementViewController.get, name="notes-engagement-get"),
]
