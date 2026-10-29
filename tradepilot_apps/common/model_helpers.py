from typing import Any

from django.db.models import Model

from tradepilot.constants import Constants
from tradepilot_apps.common.exceptions import ValidationErrors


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


def validated_filter(filter_key: str, filter_value: str, allowed: set[str]) -> dict[str, Any]:
    """Turns `filter_key` / `filter_value` into one safe equality filter. `true` and `false` become booleans."""
    if not filter_key:
        return {}
    if filter_key not in allowed:
        raise ValidationErrors([f"{Constants.invalid_column}: {filter_key}"])
    lowered = filter_value.lower()
    return {filter_key: lowered == "true"} if lowered in ("true", "false") else {filter_key: filter_value}
