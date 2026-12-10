from django.contrib import admin, messages

from tradepilot_apps.common.exceptions import AppError
from tradepilot_apps.dictionary.models import DictionaryStatus, FieldDefinition


@admin.register(FieldDefinition)
class FieldDefinitionAdmin(admin.ModelAdmin):
    """DRAFT rows can be edited here. Approving is a deliberate action by an ADMIN; APPROVED rows are read-only."""

    list_display = ("field_key", "version", "label", "module", "owner_type", "data_type", "dictionary_status")
    list_filter = ("dictionary_status", "module", "owner_type", "data_type", "cardinality")
    search_fields = ("field_key", "label")
    readonly_fields = ("dictionary_status", "version", "approved_by", "approved_at", "created_at", "updated_at")
    actions = ["approve_selected", "retire_selected"]

    def has_delete_permission(self, request, obj=None) -> bool:
        return False

    def get_readonly_fields(self, request, obj=None):
        if obj is not None and obj.dictionary_status != DictionaryStatus.DRAFT:
            return [field.name for field in FieldDefinition._meta.fields]
        return self.readonly_fields

    @admin.action(description="Approve selected DRAFT rows (ADMIN decision)")
    def approve_selected(self, request, queryset) -> None:
        approved = 0
        for definition in queryset.filter(dictionary_status=DictionaryStatus.DRAFT):
            try:
                FieldDefinition.approve(definition.pk, request.user)
                approved += 1
            except AppError as error:
                self.message_user(request, f"{definition.field_key}: {error.message}", messages.ERROR)
        self.message_user(request, f"{approved} row(s) approved.", messages.SUCCESS)

    @admin.action(description="Retire selected APPROVED rows (ADMIN decision)")
    def retire_selected(self, request, queryset) -> None:
        """A retired field leaves the profile and the dictionary list. Only an active ADMIN; DRAFT rows are left alone
        (keep them out of the file instead). Remove the field from the CSV, or mark its row DEPRECATED there, first."""
        if not (request.user.is_active and request.user.role == "ADMIN"):
            self.message_user(request, "Only an ADMIN can retire dictionary rows", messages.ERROR)
            return
        retired = 0
        for definition in queryset.filter(dictionary_status=DictionaryStatus.APPROVED):
            definition.dictionary_status = DictionaryStatus.DEPRECATED
            definition.save()
            retired += 1
        self.message_user(request, f"{retired} row(s) retired.", messages.SUCCESS)
