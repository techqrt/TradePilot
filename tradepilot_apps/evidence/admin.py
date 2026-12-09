from django import forms
from django.contrib import admin, messages
from django.http import Http404, HttpResponseRedirect
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils.html import format_html

from tradepilot_apps.common.exceptions import AppError
from tradepilot_apps.evidence.models import ConflictDecision, ConflictSet, ErasedPerson, EvidenceClaim, ProfileField, Source
from tradepilot_apps.evidence.models.conflict_set import ConflictStatus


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


class ConflictDecisionForm(forms.Form):
    """Choose one of the conflict's own claims, or leave it unresolved. A note is always required."""

    claim = forms.ModelChoiceField(queryset=EvidenceClaim.objects.none(), required=False, empty_label="(no claim chosen)")
    accept_as_unresolved = forms.BooleanField(required=False, label="Accept as unresolved (no claim chosen)")
    note = forms.CharField(widget=forms.Textarea, label="Resolution note")

    def __init__(self, *args, conflict: ConflictSet, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.fields["claim"].queryset = conflict.claims.order_by("claim_id")

    def clean(self) -> dict:
        data = super().clean()
        if data.get("claim") is None and not data.get("accept_as_unresolved"):
            raise forms.ValidationError("Choose a claim, or tick 'Accept as unresolved'.")
        if data.get("claim") is not None and data.get("accept_as_unresolved"):
            raise forms.ValidationError("Choose a claim or accept as unresolved, not both.")
        return data


@admin.register(ConflictSet)
class ConflictSetAdmin(ReadOnlyAdmin):
    """The decision itself goes through `ConflictSet.resolve` / `accept_as_unresolved`, which check the role
    (MANAGER or ADMIN), the note and that the chosen claim belongs to the conflict."""

    list_display = ("conflict_id", "company", "field_definition", "status", "resolved_by", "resolved_at", "decide")
    list_filter = ("status",)
    raw_id_fields = ("company", "field_definition", "selected_claim")

    @admin.display(description="Decision")
    def decide(self, conflict: ConflictSet) -> str:
        if conflict.status != ConflictStatus.OPEN:
            return ""
        return format_html('<a href="{}">Decide</a>', reverse("admin:evidence_conflictset_decide", args=[conflict.pk]))

    def get_urls(self) -> list:
        custom = [path("<path:object_id>/decide/", self.admin_site.admin_view(self.decide_view), name="evidence_conflictset_decide")]
        return custom + super().get_urls()

    def decide_view(self, request, object_id: str):
        if not self.has_view_permission(request):
            raise Http404
        conflict = ConflictSet.objects.select_related("company", "field_definition").filter(pk=object_id).first()
        if conflict is None:
            raise Http404
        changelist = reverse("admin:evidence_conflictset_changelist")
        if conflict.status != ConflictStatus.OPEN:
            self.message_user(request, "This conflict has already been decided.", messages.WARNING)
            return HttpResponseRedirect(changelist)
        form = ConflictDecisionForm(request.POST or None, conflict=conflict)
        if request.method == "POST" and form.is_valid():
            claim = form.cleaned_data["claim"]
            try:
                if claim is not None:
                    ConflictSet.resolve(conflict.pk, claim.pk, request.user, form.cleaned_data["note"])
                else:
                    ConflictSet.accept_as_unresolved(conflict.pk, request.user, form.cleaned_data["note"])
            except AppError as error:
                self.message_user(request, error.message, messages.ERROR)
            else:
                self.message_user(request, "Decision saved.", messages.SUCCESS)
                return HttpResponseRedirect(changelist)
        context = {**self.admin_site.each_context(request), "title": "Decide conflict", "conflict": conflict,
                   "claims": conflict.claims.order_by("claim_id"), "form": form}
        return TemplateResponse(request, "admin/evidence/conflictset/decide.html", context)


@admin.register(ConflictDecision)
class ConflictDecisionAdmin(ReadOnlyAdmin):
    list_display = ("decision_id", "conflict", "outcome", "resolved_by", "reopened_by", "created_at")
    raw_id_fields = ("conflict", "selected_claim")


@admin.register(ProfileField)
class ProfileFieldAdmin(ReadOnlyAdmin):
    list_display = ("company", "field_definition", "verification_status", "confidence", "updated_at")
    list_filter = ("verification_status",)
    search_fields = ("company__display_name", "field_definition__field_key")
    raw_id_fields = ("company", "field_definition", "conflict_set")


@admin.register(ErasedPerson)
class ErasedPersonAdmin(admin.ModelAdmin):
    """The record that an erasure happened. It holds no name. Read only: erasing is done by the `erase_person` command."""

    list_display = ("erased_person_id", "erased_by", "claims_removed", "rows_scrubbed", "created_at")

    def has_add_permission(self, request) -> bool:
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        return False

    def has_delete_permission(self, request, obj=None) -> bool:
        return False
