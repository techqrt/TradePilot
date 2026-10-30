from django.contrib import admin

from tradepilot_apps.intake.models import ImportBatch, IntakeRecord


class CreatedByAdmin(admin.ModelAdmin):
    creator_field = "created_by"

    def has_delete_permission(self, request, obj=None) -> bool:
        return False

    def save_model(self, request, obj, form, change) -> None:
        if not change:
            setattr(obj, self.creator_field, request.user)
        super().save_model(request, obj, form, change)


@admin.register(ImportBatch)
class ImportBatchAdmin(CreatedByAdmin):
    list_display = ("file_name", "row_count", "status", "created_at")
    list_filter = ("status",)
    readonly_fields = ("created_by", "created_at", "updated_at")


@admin.register(IntakeRecord)
class IntakeRecordAdmin(CreatedByAdmin):
    creator_field = "submitted_by"
    # raw_text can hold personal data: it is editable but never shown in the list.
    list_display = ("intake_id", "input_type", "company", "extraction_status", "created_at")
    list_filter = ("input_type", "extraction_status")
    raw_id_fields = ("company", "batch")
    readonly_fields = ("submitted_by", "created_at", "updated_at")
