import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import URLValidator, validate_email

from tradepilot_apps.common.exceptions import ValidationErrors
from tradepilot_apps.common.normalizers import normalize_email
from tradepilot_apps.dictionary.models import DataType, FieldDefinition

SHORT_TEXT_LIMIT = 255
LONG_TEXT_LIMIT = 20000
_PHONE = re.compile(r"^\+?\(?[0-9][0-9 ()\-.]{4,29}$")
_COUNTRY = re.compile(r"^[A-Za-z]{2}$")
_CURRENCY = re.compile(r"^[A-Za-z]{3}$")


def validate_field_value(definition: FieldDefinition, value: Any) -> Any:
    """Checks a value against the field's data type and returns its clean form, or raises ValidationErrors.

    `None` is not a value: a person clearing a field goes through ProfileService.clear_value instead.
    """
    if value is None:
        raise ValidationErrors([f"{definition.field_key}: a value is required"])
    try:
        return _clean(definition, value)
    except ValueError as error:
        raise ValidationErrors([f"{definition.field_key}: {error}"]) from error


def _clean(definition: FieldDefinition, value: Any) -> Any:
    data_type = definition.data_type
    if data_type == DataType.LIST:
        return _clean_list(value)
    if data_type == DataType.JSON:
        return value
    if data_type in (DataType.TEXT, DataType.LONG_TEXT):
        return _clean_text(value, LONG_TEXT_LIMIT if data_type == DataType.LONG_TEXT else SHORT_TEXT_LIMIT)
    if data_type == DataType.NUMBER:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("must be a number")
        return value
    if data_type == DataType.DECIMAL:
        return _clean_decimal(value)
    if data_type == DataType.BOOLEAN:
        if not isinstance(value, bool):
            raise ValueError("must be true or false")
        return value
    if data_type == DataType.DATE:
        return _clean_date(value)
    if data_type == DataType.DATETIME:
        return _clean_datetime(value)
    if data_type == DataType.ENUM:
        return _clean_enum(definition, value)
    return _clean_formatted(data_type, _clean_text(value, SHORT_TEXT_LIMIT))


def _clean_text(value: Any, limit: int) -> str:
    if not isinstance(value, str):
        raise ValueError("must be text")
    text = value.strip()
    if not text:
        raise ValueError("must not be empty")
    if len(text) > limit:
        raise ValueError(f"must be at most {limit} characters")
    return text


def _clean_list(value: Any) -> list:
    items = value if isinstance(value, list) else [value]
    if not items:
        raise ValueError("must not be an empty list")
    cleaned = []
    for item in items:
        if isinstance(item, bool) or not isinstance(item, (str, int, float)):
            raise ValueError("list items must be text or numbers")
        cleaned.append(_clean_text(item, SHORT_TEXT_LIMIT) if isinstance(item, str) else item)
    return cleaned


def _clean_decimal(value: Any) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError("must be a decimal number")
    try:
        number = Decimal(str(value).strip())
    except InvalidOperation as error:
        raise ValueError("must be a decimal number") from error
    if not number.is_finite():
        raise ValueError("must be a finite decimal number")
    return str(number)


def _clean_date(value: Any) -> str:
    try:
        return date.fromisoformat(_clean_text(value, 10)).isoformat()
    except ValueError as error:
        raise ValueError("must be a date such as 2026-12-31") from error


def _clean_datetime(value: Any) -> str:
    try:
        moment = datetime.fromisoformat(_clean_text(value, 40))
    except ValueError as error:
        raise ValueError("must be an ISO 8601 date and time") from error
    if moment.tzinfo is None:
        raise ValueError("must include a timezone, for example 2026-12-31T10:00:00+00:00")
    return moment.isoformat()


def _clean_enum(definition: FieldDefinition, value: Any) -> str:
    allowed = definition.enum_values or []
    text = _clean_text(value, SHORT_TEXT_LIMIT)
    if text not in allowed:
        raise ValueError(f'"{text}" is not allowed; allowed values: {", ".join(map(str, allowed))}')
    return text


def _clean_formatted(data_type: str, text: str) -> str:
    try:
        if data_type == DataType.URL:
            URLValidator(schemes=["http", "https"])(text)
            return text
        if data_type == DataType.EMAIL:
            validate_email(text)
            return normalize_email(text)
    except DjangoValidationError as error:
        raise ValueError(f"must be a valid {data_type.lower()}") from error
    if data_type == DataType.PHONE and _PHONE.match(text):
        return text
    if data_type == DataType.COUNTRY and _COUNTRY.match(text):
        return text.upper()
    if data_type == DataType.CURRENCY and _CURRENCY.match(text):
        return text.upper()
    raise ValueError(f"must be a valid {data_type.lower()}")
