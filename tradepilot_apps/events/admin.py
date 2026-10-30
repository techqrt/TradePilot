from django.contrib import admin

from tradepilot_apps.events.models import BusinessEvent


@admin.register(BusinessEvent)
class BusinessEventAdmin(admin.ModelAdmin):
    list_display = ("title", "company", "event_type", "event_date", "is_buying_trigger", "verification_status")
    list_filter = ("event_type", "is_buying_trigger", "verification_status")
    search_fields = ("title", "company__display_name")
    raw_id_fields = ("company", "evidence_claims")
    readonly_fields = ("created_at", "updated_at")

    def has_delete_permission(self, request, obj=None) -> bool:
        return False
