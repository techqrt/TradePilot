from django.conf import settings
from django.db import models, transaction
from django.db.models import Q
from django.utils import timezone

from tradepilot_apps.common.exceptions import BusinessRuleError, ForbiddenError, NotFoundError
from tradepilot_apps.common.model_helpers import validated_filter, validated_named_filters, validated_ordering
from tradepilot_apps.common.models import FieldModule, TimestampedModel


class DataType(models.TextChoices):
    TEXT = "TEXT"
    LONG_TEXT = "LONG_TEXT"
    NUMBER = "NUMBER"
    DECIMAL = "DECIMAL"
    BOOLEAN = "BOOLEAN"
    DATE = "DATE"
    DATETIME = "DATETIME"
    ENUM = "ENUM"
    URL = "URL"
    EMAIL = "EMAIL"
    PHONE = "PHONE"
    COUNTRY = "COUNTRY"
    CURRENCY = "CURRENCY"
    LIST = "LIST"
    JSON = "JSON"


class Cardinality(models.TextChoices):
    ONE = "ONE"
    MANY = "MANY"


class OwnerType(models.TextChoices):
    RESEARCH = "RESEARCH"  # the system or a person may write
    SALES = "SALES"  # people only
    DERIVED = "DERIVED"  # computed on read, never stored
    SYSTEM = "SYSTEM"  # identifiers written by the system only, not stored as claims


class DictionaryStatus(models.TextChoices):
    DRAFT = "DRAFT"
    APPROVED = "APPROVED"
    DEPRECATED = "DEPRECATED"


# The columns that make up a definition's content. An APPROVED row never changes any of them.
CONTENT_FIELDS = (
    "label", "module", "ui_group", "data_type", "cardinality", "enum_values", "owner_type", "allow_user_entry",
    "is_required_for_stop", "required_confidence", "min_source_categories", "description", "sort_order",
)
IMMUTABLE_WHEN_APPROVED = ("field_key", "version", "approved_by_id", "approved_at", *CONTENT_FIELDS)


class FieldDefinition(TimestampedModel):
    """One profile field of the data dictionary. Fields are rows, never columns: adding, renaming or
    regrouping a field is a data change, not a migration.

    A key can have several versions. At most one is APPROVED and at most one is DRAFT; an APPROVED row is
    never edited, a change is a new DRAFT version that replaces it when a person approves it (lock L3).
    """

    field_definition_id = models.BigAutoField(primary_key=True)
    field_key = models.CharField(max_length=255, verbose_name="Field key")
    label = models.CharField(max_length=255, verbose_name="Label")
    module = models.CharField(max_length=40, choices=FieldModule.choices, verbose_name="Module")
    ui_group = models.CharField(max_length=255, null=True, blank=True, verbose_name="UI group")
    data_type = models.CharField(max_length=12, choices=DataType.choices, verbose_name="Data type")
    cardinality = models.CharField(max_length=4, choices=Cardinality.choices, default=Cardinality.ONE, verbose_name="Cardinality")
    enum_values = models.JSONField(null=True, blank=True, verbose_name="Allowed values (ENUM)")
    owner_type = models.CharField(max_length=10, choices=OwnerType.choices, verbose_name="Owner type")
    allow_user_entry = models.BooleanField(default=False, verbose_name="Allow user entry")
    is_required_for_stop = models.BooleanField(default=False, verbose_name="Required for stop")
    required_confidence = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name="Required confidence")
    min_source_categories = models.PositiveSmallIntegerField(default=1, verbose_name="Minimum source categories")
    description = models.TextField(blank=True, default="", verbose_name="Description")
    dictionary_status = models.CharField(
        max_length=10, choices=DictionaryStatus.choices, default=DictionaryStatus.DRAFT, verbose_name="Status"
    )
    version = models.PositiveIntegerField(default=1, verbose_name="Version")
    sort_order = models.IntegerField(default=0, verbose_name="Sort order")
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, editable=False, on_delete=models.PROTECT,
        related_name="approved_field_definitions", verbose_name="Approved by",
    )
    approved_at = models.DateTimeField(null=True, blank=True, editable=False, verbose_name="Approved at")

    FILTERABLE = {"module", "owner_type", "dictionary_status", "data_type", "cardinality", "field_key"}

    class Meta:
        db_table = "field_definition"
        ordering = ["sort_order", "field_key", "version"]
        indexes = [
            models.Index(fields=["module", "sort_order"], name="field_definition_module"),
            models.Index(fields=["owner_type"], name="field_definition_owner"),
            models.Index(fields=["dictionary_status"], name="field_definition_status"),
        ]
        constraints = [
            models.UniqueConstraint(fields=["field_key", "version"], name="field_definition_key_version_unique"),
            models.UniqueConstraint(
                fields=["field_key"], condition=Q(dictionary_status="APPROVED"), name="field_definition_one_approved"
            ),
            models.UniqueConstraint(
                fields=["field_key"], condition=Q(dictionary_status="DRAFT"), name="field_definition_one_draft"
            ),
            models.CheckConstraint(
                condition=Q(required_confidence__isnull=True) | Q(required_confidence__gte=0, required_confidence__lte=100),
                name="field_definition_required_confidence_range",
            ),
            models.CheckConstraint(condition=Q(min_source_categories__gte=1), name="field_definition_min_categories"),
            models.CheckConstraint(condition=Q(version__gte=1), name="field_definition_version_positive"),
            models.CheckConstraint(
                condition=~Q(dictionary_status="APPROVED") | ~Q(data_type="ENUM") | Q(enum_values__isnull=False),
                name="field_definition_enum_has_values",
            ),
            models.CheckConstraint(
                condition=~Q(dictionary_status="APPROVED") | (Q(approved_by__isnull=False) & Q(approved_at__isnull=False)),
                name="field_definition_approved_by_a_person",
            ),
            models.CheckConstraint(
                condition=~Q(owner_type__in=["DERIVED", "SYSTEM"]) | Q(allow_user_entry=False),
                name="field_definition_derived_no_user_entry",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.field_key} v{self.version} ({self.dictionary_status})"

    def save(self, *args, **kwargs) -> None:
        self.field_key = (self.field_key or "").strip()
        self._refuse_to_edit_an_approved_row()
        super().save(*args, **kwargs)

    def _refuse_to_edit_an_approved_row(self) -> None:
        if self._state.adding:
            return
        stored = FieldDefinition.objects.filter(pk=self.pk).values().first()
        if stored is None or stored["dictionary_status"] != DictionaryStatus.APPROVED:
            return
        if self.dictionary_status not in (DictionaryStatus.APPROVED, DictionaryStatus.DEPRECATED):
            raise BusinessRuleError("An approved dictionary row can only be deprecated")
        changed = [name for name in IMMUTABLE_WHEN_APPROVED if stored[name] != getattr(self, name)]
        if changed:
            raise BusinessRuleError(
                "Approved dictionary rows are not edited in place; create a new version instead "
                f"(would change: {', '.join(changed)})"
            )

    # ---- lookups ----

    @staticmethod
    def get_live(field_key: str) -> "FieldDefinition | None":
        """The version that is in use: the APPROVED one, otherwise the DRAFT one."""
        rows = FieldDefinition.objects.filter(field_key=field_key, dictionary_status__in=["APPROVED", "DRAFT"])
        return rows.order_by("dictionary_status", "-version").first()  # "APPROVED" sorts before "DRAFT"

    @staticmethod
    def get(field_definition_id: int, values: list[str]) -> dict | None:
        return FieldDefinition.objects.filter(field_definition_id=field_definition_id).values(*values).first()

    @staticmethod
    def get_by_key(field_key: str, values: list[str]) -> dict | None:
        """The live version of a field (APPROVED, otherwise DRAFT)."""
        live = FieldDefinition.get_live(field_key)
        return FieldDefinition.get(live.field_definition_id, values) if live is not None else None

    @staticmethod
    def approved_keys(field_keys: list[str]) -> set[str]:
        """Which of these keys have an APPROVED version (the dictionary tag is shown only for those)."""
        found = FieldDefinition.objects.filter(field_key__in=field_keys, dictionary_status=DictionaryStatus.APPROVED)
        return set(found.values_list("field_key", flat=True))

    @staticmethod
    def get_all_live(values: list[str]) -> list[dict]:
        """One row per field key: the APPROVED version, or the DRAFT one while nothing is approved. Deprecated
        versions are left out. `values` must include `field_key` and `dictionary_status`."""
        rows = FieldDefinition.objects.exclude(dictionary_status=DictionaryStatus.DEPRECATED).order_by(
            "sort_order", "field_key", "dictionary_status", "-version")  # "APPROVED" sorts before "DRAFT"
        seen: set[str] = set()
        live: list[dict] = []
        for row in rows.values(*values):
            if row["field_key"] not in seen:
                seen.add(row["field_key"])
                live.append(row)
        return live

    @staticmethod
    def get_all(
        values: list[str], ordering: str | None = None, filter_key: str = "", filter_value: str = "", search_key: str = "",
        named_filters: dict | None = None,
    ) -> list[dict]:
        """Deprecated versions are listed only when asked for with a `dictionary_status` filter."""
        filters = validated_filter(filter_key, filter_value, FieldDefinition.FILTERABLE, FieldDefinition)
        filters.update(validated_named_filters(named_filters, FieldDefinition.FILTERABLE))
        rows = FieldDefinition.objects.filter(**filters)
        if "dictionary_status" not in filters:
            rows = rows.exclude(dictionary_status=DictionaryStatus.DEPRECATED)
        if search_key.strip():
            rows = rows.filter(Q(field_key__icontains=search_key.strip()) | Q(label__icontains=search_key.strip()))
        return list(rows.order_by(*validated_ordering(FieldDefinition, ordering)).values(*values))

    # ---- versions and approval ----

    @staticmethod
    def new_draft_version(field_key: str, changes: dict) -> "FieldDefinition":
        """Starts the next version of a field as a DRAFT. The current APPROVED version keeps serving until a
        person approves the new one."""
        with transaction.atomic():
            versions = FieldDefinition.objects.filter(field_key=field_key)
            latest = versions.order_by("-version").first()
            if latest is None:
                raise NotFoundError("Field not found")
            if versions.filter(dictionary_status=DictionaryStatus.DRAFT).exists():
                raise BusinessRuleError("This field already has a DRAFT version; edit or approve it first")
            if not versions.filter(dictionary_status=DictionaryStatus.APPROVED).exists():
                raise BusinessRuleError("Only an APPROVED field needs a new version; edit the DRAFT row instead")
            unknown = set(changes) - set(CONTENT_FIELDS)
            if unknown:
                raise BusinessRuleError(f"Cannot change: {', '.join(sorted(unknown))}")
            content = {name: getattr(latest, name) for name in CONTENT_FIELDS}
            return FieldDefinition.objects.create(
                field_key=field_key, version=latest.version + 1, dictionary_status=DictionaryStatus.DRAFT,
                **{**content, **changes},
            )

    @staticmethod
    def approve(field_definition_id: int, approved_by) -> "FieldDefinition":
        """Only an active ADMIN may approve, and only a DRAFT. Approving a new version deprecates the previous
        APPROVED one and moves the companies' profile values and open conflicts to the new row."""
        if not (approved_by and approved_by.is_active and approved_by.role == "ADMIN"):
            raise ForbiddenError("Only an ADMIN can approve dictionary rows")
        with transaction.atomic():
            draft = FieldDefinition.objects.select_for_update().filter(pk=field_definition_id).first()
            if draft is None:
                raise NotFoundError("Field not found")
            if draft.dictionary_status != DictionaryStatus.DRAFT:
                raise BusinessRuleError("Only a DRAFT row can be approved")
            previous = FieldDefinition.objects.filter(
                field_key=draft.field_key, dictionary_status=DictionaryStatus.APPROVED
            ).first()
            if previous is not None:
                previous.dictionary_status = DictionaryStatus.DEPRECATED
                previous.save()
            draft.dictionary_status = DictionaryStatus.APPROVED
            draft.approved_by = approved_by
            draft.approved_at = timezone.now()
            draft.save()
            if previous is not None:
                FieldDefinition._move_to_new_version(previous, draft)
            return draft

    @staticmethod
    def _move_to_new_version(previous: "FieldDefinition", current: "FieldDefinition") -> None:
        from tradepilot_apps.evidence.models import ConflictSet, ProfileField

        now = timezone.now()
        ProfileField.objects.filter(field_definition=previous).update(field_definition=current, updated_at=now)
        ConflictSet.objects.filter(field_definition=previous, status="OPEN").update(field_definition=current, updated_at=now)
