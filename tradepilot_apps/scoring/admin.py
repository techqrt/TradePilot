from django.contrib import admin, messages

from tradepilot_apps.common.exceptions import AppError
from tradepilot_apps.scoring.models import (
    ConfigStatus,
    FitConfig,
    FitScore,
    OpportunityScore,
    OpportunityScoreComponent,
    ProductOpportunity,
    ScoringConfig,
)


class ReadOnlyAdmin(admin.ModelAdmin):
    """Scores and recommendations are written by services, never typed in here."""

    def has_add_permission(self, request) -> bool:
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        return False

    def has_delete_permission(self, request, obj=None) -> bool:
        return False


@admin.register(ScoringConfig)
class ScoringConfigAdmin(admin.ModelAdmin):
    """DRAFT configs can be edited here. Activating is a deliberate ADMIN action; nothing is ever active by default."""

    list_display = ("version", "status", "approved_by", "approved_at")
    list_filter = ("status",)
    readonly_fields = ("status", "approved_by", "approved_at", "created_at", "updated_at")
    actions = ["activate_selected"]

    def has_delete_permission(self, request, obj=None) -> bool:
        return False

    def get_readonly_fields(self, request, obj=None):
        if obj is not None and obj.status != ConfigStatus.DRAFT:
            return [field.name for field in ScoringConfig._meta.fields]
        return self.readonly_fields

    @admin.action(description="Activate selected DRAFT configs (ADMIN decision)")
    def activate_selected(self, request, queryset) -> None:
        activated = 0
        for config in queryset.filter(status=ConfigStatus.DRAFT):
            try:
                ScoringConfig.activate(config.pk, request.user)
                activated += 1
            except AppError as error:
                self.message_user(request, f"Version {config.version}: {error.message}", messages.ERROR)
        self.message_user(request, f"{activated} config(s) activated.", messages.SUCCESS)


@admin.register(OpportunityScore)
class OpportunityScoreAdmin(ReadOnlyAdmin):
    list_display = ("score_id", "company", "overall_score", "priority_tier", "scored_by_type", "computed_at")
    list_filter = ("scored_by_type", "priority_tier")
    raw_id_fields = ("company", "config", "research_run", "scored_by")


@admin.register(OpportunityScoreComponent)
class OpportunityScoreComponentAdmin(ReadOnlyAdmin):
    list_display = ("score", "dimension", "value", "weight_used")
    list_filter = ("dimension",)
    raw_id_fields = ("score",)


@admin.register(ProductOpportunity)
class ProductOpportunityAdmin(ReadOnlyAdmin):
    list_display = ("title", "company", "opportunity_kind", "rank", "verification_status")
    list_filter = ("opportunity_kind", "verification_status")
    search_fields = ("title", "company__display_name")
    raw_id_fields = ("company", "capability", "research_run")


@admin.register(FitConfig)
class FitConfigAdmin(admin.ModelAdmin):
    """DRAFT fit configs can be edited here. Activating is a deliberate ADMIN action; nothing is ever active by default."""

    list_display = ("version", "status", "approved_by", "approved_at")
    list_filter = ("status",)
    readonly_fields = ("status", "approved_by", "approved_at", "created_at", "updated_at")
    actions = ["activate_selected"]

    def has_delete_permission(self, request, obj=None) -> bool:
        return False

    def get_readonly_fields(self, request, obj=None):
        if obj is not None and obj.status != ConfigStatus.DRAFT:
            return [field.name for field in FitConfig._meta.fields]
        return self.readonly_fields

    @admin.action(description="Activate selected DRAFT fit configs (ADMIN decision)")
    def activate_selected(self, request, queryset) -> None:
        activated = 0
        for config in queryset.filter(status=ConfigStatus.DRAFT):
            try:
                FitConfig.activate(config.pk, request.user)
                activated += 1
            except AppError as error:
                self.message_user(request, f"Version {config.version}: {error.message}", messages.ERROR)
        self.message_user(request, f"{activated} fit config(s) activated.", messages.SUCCESS)


@admin.register(FitScore)
class FitScoreAdmin(ReadOnlyAdmin):
    list_display = ("fit_score_id", "company", "overall_score", "scored_by", "computed_at")
    raw_id_fields = ("company", "fit_config", "scored_by")
