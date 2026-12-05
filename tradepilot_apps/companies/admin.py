from django.contrib import admin

from tradepilot_apps.companies.models import (
    Company,
    CompanyAlias,
    CompanyLegalEntity,
    CompanyProviderRecord,
    CompanyRelationship,
    Contact,
    LegalEntity,
    LegalEntityRegistryPage,
    LegalEntityRelationship,
)


class SoftDeleteAdmin(admin.ModelAdmin):
    """Companies and contacts are deactivated, never deleted: the delete button is off."""

    def has_delete_permission(self, request, obj=None) -> bool:
        return False


class CreatedByAdmin(SoftDeleteAdmin):
    def save_model(self, request, obj, form, change) -> None:
        if not change:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)


@admin.register(Company)
class CompanyAdmin(CreatedByAdmin):
    list_display = ("display_name", "entity_kind", "primary_domain", "country_code", "owner", "is_active")
    list_filter = ("entity_kind", "is_active", "country_code")
    search_fields = ("display_name", "normalized_name", "primary_domain")
    # Written by the system or by a confirmed merge, never typed in here.
    readonly_fields = (
        "normalized_name", "identity_confidence", "identity_resolved_at", "merged_into",
        "created_by", "created_at", "updated_at",
    )


@admin.register(Contact)
class ContactAdmin(CreatedByAdmin):
    # Email and phone are personal data: searchable, but not shown in the list.
    list_display = ("full_name", "company", "job_title", "buying_role", "data_origin", "is_active")
    list_filter = ("buying_role", "data_origin", "is_active", "do_not_contact")
    search_fields = ("full_name", "email")
    raw_id_fields = ("company",)
    readonly_fields = ("created_by", "created_at", "updated_at")


@admin.register(CompanyAlias)
class CompanyAliasAdmin(admin.ModelAdmin):
    list_display = ("value", "alias_type", "company", "verification_status")
    list_filter = ("alias_type", "verification_status")
    search_fields = ("value", "normalized_value")
    raw_id_fields = ("company",)
    readonly_fields = ("normalized_value", "created_at", "updated_at")


@admin.register(LegalEntity)
class LegalEntityAdmin(SoftDeleteAdmin):
    list_display = ("legal_name", "lei", "jurisdiction", "entity_status", "verification_status")
    list_filter = ("entity_status", "verification_status")
    search_fields = ("legal_name", "lei", "registration_number")
    readonly_fields = ("created_at", "updated_at")


@admin.register(CompanyLegalEntity)
class CompanyLegalEntityAdmin(SoftDeleteAdmin):
    list_display = ("company", "legal_entity", "link_type", "verification_status", "decided_by", "decided_at")
    list_filter = ("link_type",)
    raw_id_fields = ("company", "legal_entity")
    readonly_fields = ("decided_by", "decided_at", "created_at", "updated_at")


@admin.register(LegalEntityRelationship)
class LegalEntityRelationshipAdmin(SoftDeleteAdmin):
    list_display = ("child", "relationship_type", "parent", "verification_status")
    list_filter = ("relationship_type",)
    raw_id_fields = ("child", "parent")
    readonly_fields = ("created_at", "updated_at")


@admin.register(CompanyRelationship)
class CompanyRelationshipAdmin(SoftDeleteAdmin):
    list_display = ("company", "relationship_type", "related_company", "related_name", "channel_scope", "verification_status")
    list_filter = ("relationship_type", "channel_scope", "verification_status")
    raw_id_fields = ("company", "related_company")
    readonly_fields = ("created_at", "updated_at")


@admin.register(LegalEntityRegistryPage)
class LegalEntityRegistryPageAdmin(admin.ModelAdmin):
    """What GLEIF returned. Read only: it is replaced by asking GLEIF again, never typed."""

    list_display = ("legal_entity", "dataset", "page_number", "row_count", "total_rows", "created_at")
    list_filter = ("dataset",)
    search_fields = ("legal_entity__lei", "legal_entity__legal_name")

    def has_add_permission(self, request) -> bool:
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        return False


@admin.register(CompanyProviderRecord)
class CompanyProviderRecordAdmin(admin.ModelAdmin):
    """What a provider returned. Read only."""

    list_display = ("company", "provider_code", "dataset", "updated_at")
    list_filter = ("provider_code", "dataset")
    search_fields = ("company__display_name",)

    def has_add_permission(self, request) -> bool:
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        return False
