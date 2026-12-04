"""What a person may save in the pipeline fields. The dictionary holds their data types; these are the rules the types cannot
say (owner decision 2026-12-04: a fixed stage list, one currency, one opportunity per company). Values saved before the rules
are left as they are: reads show them, and `stage_of`, `money_of` and `probability_of` say whether they can be counted."""

from decimal import Decimal, InvalidOperation

from tradepilot.constants import Constants
from tradepilot_apps.common.exceptions import ValidationErrors

STAGE_KEY = "internal.opportunity_stage"
VALUE_KEY = "internal.opportunity_value"
PROBABILITY_KEY = "internal.opportunity_probability"
FIRST_ORDER_KEY = "internal.first_order_value"
MONEY_KEYS = (VALUE_KEY, FIRST_ORDER_KEY)
PIPELINE_STAGES = ("Research", "Contacted", "Qualified", "Quotation", "Negotiation", "Won", "Lost")
MONEY_LIMIT = Decimal("1000000000000")


def stage_of(value) -> str | None:
    """The stage as the list spells it, or None when the text is not one of the stages."""
    text = value.strip().casefold() if isinstance(value, str) else ""
    return next((stage for stage in PIPELINE_STAGES if stage.casefold() == text), None)


def _number(value) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, str, Decimal)):
        return None
    try:
        number = Decimal(str(value).strip())
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def money_of(value) -> Decimal | None:
    number = _number(value)
    if number is None or not 0 <= number < MONEY_LIMIT or number != number.quantize(Decimal("0.01")):
        return None
    return number


def probability_of(value) -> Decimal | None:
    number = _number(value)
    return number if number is not None and 0 <= number <= 100 else None


def check_sales_value(field_key: str, value):
    """The value to save, or ValidationErrors. A value of the wrong type is passed on: the data type check names that."""
    if field_key == STAGE_KEY and isinstance(value, str) and value.strip():
        stage = stage_of(value)
        if stage is None:
            raise ValidationErrors([{field_key: [f"{Constants.stage_not_allowed}: {', '.join(PIPELINE_STAGES)}"]}])
        return stage
    if field_key in MONEY_KEYS and _number(value) is not None and money_of(value) is None:
        raise ValidationErrors([{field_key: [Constants.money_range]}])
    if field_key == PROBABILITY_KEY and _number(value) is not None and probability_of(value) is None:
        raise ValidationErrors([{field_key: [Constants.probability_range]}])
    return value
