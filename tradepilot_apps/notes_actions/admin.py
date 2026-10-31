from django.contrib import admin

from tradepilot_apps.notes_actions.models import Action, ActionSuggestion, Note


class ReadOnlyAdmin(admin.ModelAdmin):
    """Notes, actions and suggestions follow ownership rules (the author, the assignee, the intake service), so a
    form here would bypass them. The admin site is for looking, not writing."""

    def has_add_permission(self, request) -> bool:
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        return False

    def has_delete_permission(self, request, obj=None) -> bool:
        return False


@admin.register(Note)
class NoteAdmin(ReadOnlyAdmin):
    # The body can hold personal data, so the list never shows it.
    list_display = ("note_id", "company", "note_type", "verification_status", "created_by", "created_at")
    list_filter = ("note_type", "verification_status", "is_active")
    raw_id_fields = ("company", "contact", "action", "about_claim", "parent_note", "created_by", "evidence_claims")


@admin.register(Action)
class ActionAdmin(ReadOnlyAdmin):
    list_display = ("action_id", "company", "action_type", "status", "priority", "due_at", "assigned_to")
    list_filter = ("status", "action_type", "priority", "origin", "is_active")
    search_fields = ("title", "company__display_name")
    raw_id_fields = ("company", "contact", "assigned_to", "created_by", "source_suggestion")


@admin.register(ActionSuggestion)
class ActionSuggestionAdmin(ReadOnlyAdmin):
    list_display = ("suggestion_id", "company", "suggestion_type", "state", "priority_hint", "generated_at")
    list_filter = ("suggestion_type", "state")
    search_fields = ("title", "company__display_name")
    raw_id_fields = ("company", "contact", "research_run", "decided_by", "evidence_claims")
