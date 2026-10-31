from django.contrib import admin

from tradepilot_apps.activity_log.models import ActivityLog, ArchiveLog


class ReadOnlyLogAdmin(admin.ModelAdmin):
    """An audit trail nobody edits or deletes from the admin site."""

    list_display = ("log_id", "created_at", "user", "action", "model", "method", "end_point")
    list_filter = ("action", "model", "method")
    search_fields = ("end_point", "request_id")
    raw_id_fields = ("user",)

    def has_add_permission(self, request) -> bool:
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        return False

    def has_delete_permission(self, request, obj=None) -> bool:
        return False


admin.site.register(ActivityLog, ReadOnlyLogAdmin)
admin.site.register(ArchiveLog, ReadOnlyLogAdmin)
