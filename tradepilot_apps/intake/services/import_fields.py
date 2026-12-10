"""What a row of a file can fill, and which column names suggest which field."""

from tradepilot_apps.common.exceptions import AppError, ValidationErrors
from tradepilot_apps.common.normalizers import normalize_name
from tradepilot_apps.dictionary.models import FieldDefinition
from tradepilot_apps.evidence.services import sales_rules
from tradepilot_apps.evidence.services.guards import assert_writable

COMPANY_NAME = "company_name"
# import field -> column names that suggest it, best first (compared without case or punctuation)
SYNONYMS = {
    "company_name": ("company name", "company", "account name", "account", "organisation", "organization", "business name", "prospect", "name"),
    "website": ("website", "company website", "domain", "web", "url"),
    "country": ("country", "country code"),
    "product_category": ("product category", "primary product category", "category", "product"),
    "buyer_type": ("buyer type", "business model", "business type"),
    "contact_name": ("contact name", "contact person", "contact", "full name"),
    "contact_job_title": ("job title", "contact title", "designation", "position", "title"),
    "contact_email": ("email", "contact email", "email address", "e mail"),
    "contact_phone": ("phone", "contact phone", "phone number", "telephone", "mobile"),
    "stage": ("stage", "opportunity stage", "pipeline stage"),
    "opportunity_value": ("opportunity value", "deal value", "value", "amount"),
    "probability": ("probability", "win probability"),
    "expected_order_date": ("expected order date", "order date", "expected date"),
    "lead_source": ("lead source", "prospect source"),
    "note": ("note", "notes", "comments", "remarks"),
}
FIELDS = tuple(SYNONYMS)
# the fields that are saved as profile values (a user-provided claim) -> dictionary key
PROFILE_FIELDS = {
    "product_category": "product.primary_product_category", "buyer_type": "company.business_model",
    "stage": sales_rules.STAGE_KEY, "opportunity_value": sales_rules.VALUE_KEY,
    "probability": sales_rules.PROBABILITY_KEY, "expected_order_date": "internal.expected_order_date",
    "lead_source": "internal.lead_source",
}
LEAD_SOURCE = "lead_source"
IMPORTED_LEAD_SOURCE = "IMPORT"  # what a company created by an import gets when the file has no lead source


def suggest_mapping(columns: list[str]) -> dict[str, str]:
    by_name: dict[str, str] = {}
    for column in columns:
        by_name.setdefault(normalize_name(column), column)
    mapping: dict[str, str] = {}
    for field, names in SYNONYMS.items():
        found = next((by_name[name] for name in names if name in by_name and by_name[name] not in mapping.values()), None)
        if found is not None:
            mapping[field] = found
    return mapping


def definitions_for(fields) -> dict[str, FieldDefinition]:
    """import field -> the live dictionary field that stores it, for those of `fields` that have one."""
    found = {field: FieldDefinition.get_live(PROFILE_FIELDS[field]) for field in fields if field in PROFILE_FIELDS}
    return {field: definition for field, definition in found.items() if definition is not None}


def checked_mapping(mapping: dict, columns: list[str]) -> dict[str, str]:
    """The mapping to save: only filled entries, every field and column known, the company name present, and every profile
    field available for a person to write. Every problem is reported at once."""
    chosen = {field: column for field, column in mapping.items() if column}
    problems = [f"Unknown field: {field}. Allowed: {', '.join(FIELDS)}" for field in mapping if field not in FIELDS]
    problems += [f"The file has no column named {column!r}" for column in chosen.values() if column not in columns]
    if COMPANY_NAME not in chosen:
        problems.append(f"Map a column to {COMPANY_NAME}: every company needs a name")
    definitions = definitions_for(chosen)
    for field in chosen:
        if field not in PROFILE_FIELDS:
            continue
        if field not in definitions:
            problems.append(f"{field} cannot be saved: {PROFILE_FIELDS[field]} is not in the field dictionary")
            continue
        try:
            assert_writable(definitions[field], human=True)
        except AppError as error:
            problems.append(f"{field} cannot be saved: {error.message}")
    if problems:
        raise ValidationErrors([{"mapping": problems}])
    return {field: chosen[field] for field in FIELDS if field in chosen}
