from django.contrib import admin

from tradepilot_apps.tanshu.models import TanshuCapability, TanshuProfile


@admin.register(TanshuCapability)
class TanshuCapabilityAdmin(admin.ModelAdmin):
    """Tanshu staff enter the catalogue here. Rows are deactivated, never deleted."""

    list_display = ("product_name", "category", "moq_min", "moq_max", "price_currency", "lead_time_days", "is_active")
    list_filter = ("category", "is_active")
    search_fields = ("product_name", "category")
    readonly_fields = ("created_by", "created_at", "updated_at")

    def save_model(self, request, obj, form, change) -> None:
        if not change:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)

    def has_delete_permission(self, request, obj=None) -> bool:
        return False


@admin.register(TanshuProfile)
class TanshuProfileAdmin(admin.ModelAdmin):
    """One record about Tanshu itself."""

    list_display = ("company_name", "website", "updated_by", "updated_at")
    readonly_fields = ("updated_by", "created_at", "updated_at")

    def save_model(self, request, obj, form, change) -> None:
        obj.updated_by = request.user
        super().save_model(request, obj, form, change)

    def has_add_permission(self, request) -> bool:
        return not TanshuProfile.objects.exists()

    def has_delete_permission(self, request, obj=None) -> bool:
        return False
