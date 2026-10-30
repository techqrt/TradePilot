from django.contrib import admin

from tradepilot_apps.research.models import ResearchQuestion, ResearchRun


@admin.register(ResearchRun)
class ResearchRunAdmin(admin.ModelAdmin):
    list_display = ("run_id", "company", "status", "queries_used", "max_source_queries", "created_at")
    list_filter = ("status",)
    raw_id_fields = ("company",)
    readonly_fields = ("created_at", "updated_at")

    def has_delete_permission(self, request, obj=None) -> bool:
        return False


@admin.register(ResearchQuestion)
class ResearchQuestionAdmin(admin.ModelAdmin):
    list_display = ("question_id", "run", "agent_type", "status", "sort_order")
    list_filter = ("agent_type", "status")
    raw_id_fields = ("run", "parent")
    filter_horizontal = ("target_fields",)
    readonly_fields = ("created_at", "updated_at")

    def has_delete_permission(self, request, obj=None) -> bool:
        return False
