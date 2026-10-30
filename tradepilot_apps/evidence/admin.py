from django.contrib import admin

from tradepilot_apps.evidence.models import ConflictSet, EvidenceClaim, ProfileField, Source


class ReadOnlyAdmin(admin.ModelAdmin):
    """Claims, conflicts and profile rows are written only through EvidenceIntake and ProfileService, so a
    form here cannot bypass the ownership, supersession and conflict rules."""

    def has_add_permission(self, request) -> bool:
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        return False

    def has_delete_permission(self, request, obj=None) -> bool:
        return False


@admin.register(Source)
class SourceAdmin(admin.ModelAdmin):
    """Sources can be added and their compliance status reviewed here; they are never deleted."""

    list_display = ("title", "source_type", "provider", "compliance_status", "retrieved_at")
    list_filter = ("source_type", "compliance_status", "provider")
    search_fields = ("title", "url", "publisher")
    readonly_fields = ("created_at", "updated_at")

    def has_delete_permission(self, request, obj=None) -> bool:
        return False


@admin.register(EvidenceClaim)
class EvidenceClaimAdmin(ReadOnlyAdmin):
    list_display = ("claim_id", "company", "field_definition", "verification_status", "source_type", "superseded_by")
    list_filter = ("verification_status", "source_type", "is_ai_generated", "evidence_scope")
    search_fields = ("company__display_name", "field_definition__field_key")
    raw_id_fields = ("company", "field_definition", "source", "intake", "research_run", "research_question", "conflict_set", "superseded_by")


@admin.register(ConflictSet)
class ConflictSetAdmin(ReadOnlyAdmin):
    list_display = ("conflict_id", "company", "field_definition", "status", "resolved_by", "resolved_at")
    list_filter = ("status",)
    raw_id_fields = ("company", "field_definition", "selected_claim")


@admin.register(ProfileField)
class ProfileFieldAdmin(ReadOnlyAdmin):
    list_display = ("company", "field_definition", "verification_status", "confidence", "updated_at")
    list_filter = ("verification_status",)
    search_fields = ("company__display_name", "field_definition__field_key")
    raw_id_fields = ("company", "field_definition", "conflict_set")
