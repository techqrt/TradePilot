from tradepilot_apps.common.exceptions import BusinessRuleError, ForbiddenError
from tradepilot_apps.dictionary.models import DictionaryStatus, FieldDefinition, OwnerType

# Fields whose value lives in a typed column instead of the profile store (design lock L15).
COLUMN_BACKED_KEYS = {"internal.sales_owner": "Company.owner"}


def assert_writable(definition: FieldDefinition, *, human: bool) -> None:
    """The single place that decides who may write a field. Every write path calls it, so a sales-owned
    field cannot be written by the system or by AI code, and a derived field cannot be written by anyone."""
    key = definition.field_key
    if key in COLUMN_BACKED_KEYS:
        raise BusinessRuleError(f"{key} is stored on {COLUMN_BACKED_KEYS[key]}, not as a profile value")
    if definition.owner_type == OwnerType.DERIVED:
        raise BusinessRuleError(f"{key} is computed from other records and is never written")
    if definition.owner_type == OwnerType.SYSTEM:
        raise BusinessRuleError(f"{key} is a system identifier, not a profile value")
    if definition.dictionary_status == DictionaryStatus.DEPRECATED:
        raise BusinessRuleError(f"{key} version {definition.version} is deprecated; use the current version")
    if definition.owner_type == OwnerType.SALES and not human:
        raise ForbiddenError(f"{key} is sales-owned and can only be written by a person")
    if human and not definition.allow_user_entry:
        raise ForbiddenError(f"{key} does not accept user entry")
