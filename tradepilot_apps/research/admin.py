from django.contrib import admin

from tradepilot_apps.research.models import ProviderCallLog, ProviderConfig, ResearchGap, ResearchQuestion, ResearchRun, ResearchStep, SourceQuery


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


class ReadOnlyAdmin(admin.ModelAdmin):
    """Written only by the research services; a form here would bypass them."""

    def has_add_permission(self, request) -> bool:
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        return False

    def has_delete_permission(self, request, obj=None) -> bool:
        return False


@admin.register(ResearchStep)
class ResearchStepAdmin(ReadOnlyAdmin):
    list_display = ("step_id", "run", "position", "agent_type", "status", "attempts", "queries_used", "failure_code")
    list_filter = ("status", "agent_type")
    raw_id_fields = ("run",)


@admin.register(SourceQuery)
class SourceQueryAdmin(ReadOnlyAdmin):
    list_display = ("source_query_id", "question", "source_type", "provider", "outcome", "result_count", "executed_at")
    list_filter = ("outcome", "source_type", "provider")
    raw_id_fields = ("question",)


@admin.register(ProviderCallLog)
class ProviderCallLogAdmin(ReadOnlyAdmin):
    list_display = ("call_id", "run", "prompt_label", "kind", "outcome", "tokens_in", "tokens_out", "searches", "cost", "created_at")
    list_filter = ("provider_code", "kind", "outcome", "prompt_label")
    raw_id_fields = ("research_question", "run", "step")

    @admin.display(description="Estimated cost")
    def cost(self, obj) -> str:
        from tradepilot_apps.research.providers.pricing import dollars

        return dollars(obj.cost_micros) if obj.is_priced else "price unknown"


@admin.register(ResearchGap)
class ResearchGapAdmin(admin.ModelAdmin):
    """People can close a gap or mark it as not worth resolving; gaps are never deleted."""

    list_display = ("gap_id", "company", "field_definition", "reason", "status", "created_at")
    list_filter = ("status", "reason")
    search_fields = ("company__display_name", "field_definition__field_key", "description")
    raw_id_fields = ("company", "field_definition", "run", "resolved_by_claim")
    readonly_fields = ("decided_by", "decided_at", "decision_note", "created_at", "updated_at")

    def has_delete_permission(self, request, obj=None) -> bool:
        return False


@admin.register(ProviderConfig)
class ProviderConfigAdmin(admin.ModelAdmin):
    """Flags and notes only. There is no field for a key: keys live in environment variables."""

    list_display = ("provider_code", "is_enabled", "access_verified", "access_verified_at", "rate_limit_per_minute")
    list_filter = ("is_enabled", "access_verified")
    readonly_fields = ("access_verified_at", "created_at", "updated_at")

    def has_delete_permission(self, request, obj=None) -> bool:
        return False
