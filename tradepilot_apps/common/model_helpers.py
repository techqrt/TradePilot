from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import BooleanField, Model
from django.db.models.functions import Lower

from tradepilot.constants import Constants
from tradepilot_apps.common.exceptions import ConflictError, ValidationErrors


def apply_fields(instance: Model, fields: dict[str, Any], allowed: set[str]) -> list[str]:
    """Copies `fields` onto `instance` and returns the names it changed.

    Only keys that are present are touched, so "not provided" and "set to null" are different:
    `{"country_code": None}` clears the column, an absent key leaves it alone. Columns outside `allowed`
    are rejected (system-written or immutable), and None is refused for a column that cannot be null.
    """
    problems = []
    for name, value in fields.items():
        if name not in allowed:
            problems.append(f"{Constants.invalid_column}: {name}")
        elif value is None and not instance._meta.get_field(name).null:
            problems.append(f"{name} cannot be cleared")
    if problems:
        raise ValidationErrors(problems)
    for name, value in fields.items():
        setattr(instance, name, value)
    return list(fields)


def validated_ordering(model: type[Model], ordering: str | None) -> list[str]:
    """`ordering` is a column name, optionally with a leading `-`. Anything that is not a column of the
    model is rejected, so a client string never reaches `order_by` unchecked. The primary key breaks ties."""
    primary_key = model._meta.pk.attname
    if not ordering:
        return [*model._meta.ordering] or [primary_key]
    column = ordering.lstrip("-")
    columns = {field.attname for field in model._meta.concrete_fields}
    if column not in columns:
        raise ValidationErrors([f"{Constants.invalid_column}: {column}"])
    return [ordering, primary_key]


def validated_filter(filter_key: str, filter_value: str, allowed: set[str], model: type[Model]) -> dict[str, Any]:
    """Turns `filter_key` / `filter_value` into one safe equality filter, converted to the column's type. A value the
    column cannot hold is a 400, never a database error."""
    if not filter_key:
        return {}
    if filter_key not in allowed:
        raise ValidationErrors([f"{Constants.invalid_column}: {filter_key}"])
    return {filter_key: _column_value(model, filter_key, filter_value)}


def _column_value(model: type[Model], column: str, text: str) -> Any:
    field = None
    for part in column.split("__"):  # 'field_definition__field_key' walks to the related model
        field = model._meta.get_field(part)
        model = getattr(field, "related_model", None) or model
    if isinstance(field, BooleanField):
        if text.lower() in ("true", "false"):
            return text.lower() == "true"
    else:
        try:
            value = field.to_python(text)
        except (DjangoValidationError, ValueError, TypeError):
            value = None
        if value is not None and not (isinstance(value, int) and abs(value) >= 2**63):
            return value
    raise ValidationErrors([f"{Constants.invalid_filter_value}: {column}"])


def validated_named_filters(named_filters: dict[str, Any] | None, allowed: set[str]) -> dict[str, Any]:
    """Several equality filters given as {column: value}. Values keep their type; a column that is not
    allowed is rejected, and a value of None means the client did not send that filter."""
    problems = [f"{Constants.invalid_column}: {column}" for column in (named_filters or {}) if column not in allowed]
    if problems:
        raise ValidationErrors(problems)
    return {column: value for column, value in (named_filters or {}).items() if value is not None}


def case_insensitive(order: list[str], columns: set[str]) -> list:
    """Sorts the given text columns without regard to letter case, so names come out alphabetical on every
    database (the default text order depends on the database and its collation)."""
    result: list = []
    for item in order:
        name = item.lstrip("-")
        if name in columns:
            result.append(Lower(name).desc() if item.startswith("-") else Lower(name).asc())
        else:
            result.append(item)
    return result


def assert_unchanged(instance, expected_updated_at) -> None:
    """The optional version check of an update: the caller sends back the `updatedAt` it read. If the stored row has
    moved on since, nothing is written (409). Call inside a transaction; without a value nothing is checked."""
    if expected_updated_at is None:
        return
    stored = type(instance).objects.select_for_update().filter(pk=instance.pk).values_list("updated_at", flat=True).first()
    if stored != expected_updated_at:
        raise ConflictError(Constants.changed_since_read)
