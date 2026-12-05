"""Turns one stored row into the values it would create, lists what is wrong with it, and finds likely duplicates: the same
website, or the same name and country, as an existing company or an earlier row of the file."""

import json
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_email

from tradepilot.constants import Constants
from tradepilot_apps.common.countries import country_code
from tradepilot_apps.common.exceptions import ValidationErrors
from tradepilot_apps.common.normalizers import is_valid_domain, normalize_domain, normalize_email, normalize_name
from tradepilot_apps.companies.models import Company
from tradepilot_apps.dictionary.value_validation import validate_field_value
from tradepilot_apps.evidence.models import ErasedPerson
from tradepilot_apps.evidence.services import sales_rules
from tradepilot_apps.evidence.services.erasure import MARK
from tradepilot_apps.intake.services.import_fields import COMPANY_NAME, PROFILE_FIELDS

SAME_WEBSITE, SAME_NAME_AND_COUNTRY = "SAME_WEBSITE", "SAME_NAME_AND_COUNTRY"
LENGTHS = {COMPANY_NAME: 255, "contact_name": 255, "contact_job_title": 255, "contact_phone": 50, "contact_email": 254, "note": 5000}
CONTACT_DETAILS = ("contact_job_title", "contact_email", "contact_phone")


@dataclass
class CheckedRow:
    name: str = ""
    company: dict = field(default_factory=dict)  # optional Company columns
    contact: dict | None = None  # Contact columns, full_name included
    profile: dict = field(default_factory=dict)  # import field -> clean value
    note: str = ""
    errors: list[dict] = field(default_factory=list)

    def problem(self, import_field: str | None, message: str) -> None:
        self.errors.append({"field": import_field, "message": message})


def stored_cells(raw_text: str | None, width: int) -> list[str] | None:
    """The cells as uploaded, or None when the stored row can no longer be read (an erasure can rewrite it)."""
    try:
        cells = json.loads(raw_text or "")
    except ValueError:
        return None
    if not isinstance(cells, list) or len(cells) != width or not all(isinstance(cell, str) for cell in cells):
        return None
    return cells


def check_row(cells: list[str] | None, columns: list[str], mapping: dict, definitions: dict) -> CheckedRow:
    row = CheckedRow()
    if cells is None:
        row.problem(None, Constants.import_row_unreadable)
        return row
    by_column = dict(zip(columns, cells))
    values = {name: by_column.get(column, "").strip() for name, column in mapping.items()}
    values = {name: value for name, value in values.items() if value}
    for name, value in values.items():
        if MARK in value:
            row.problem(name, Constants.import_value_erased)
        elif len(value) > LENGTHS.get(name, 20000):
            row.problem(name, f"Must be at most {LENGTHS.get(name, 20000)} characters")
    row.name = values.get(COMPANY_NAME, "")
    if not row.name:
        row.problem(COMPANY_NAME, "A company name is required")
    _check_company(row, values)
    _check_contact(row, values)
    for name in PROFILE_FIELDS:
        if name in values:
            _check_profile(row, name, values[name], definitions.get(name))
    row.note = values.get("note", "")
    return row


def _check_company(row: CheckedRow, values: dict) -> None:
    if "website" in values:
        domain = normalize_domain(values["website"])
        if is_valid_domain(domain):
            row.company["primary_domain"] = domain
        else:
            row.problem("website", "Enter a website such as example.com")
    if "country" in values:
        text = values["country"]
        code = country_code(text) or (text.upper() if len(text) == 2 and text.isascii() and text.isalpha() else None)
        if code:
            row.company["country_code"] = code
        else:
            row.problem("country", "Unknown country. Use the two-letter code, for example SE")


def _check_contact(row: CheckedRow, values: dict) -> None:
    name = values.get("contact_name", "")
    if not name:
        if any(detail in values for detail in CONTACT_DETAILS):
            row.problem("contact_name", "A contact needs a name")
        return
    contact = {"full_name": name}
    for column, source in (("job_title", "contact_job_title"), ("phone", "contact_phone"), ("email", "contact_email")):
        if source in values:
            contact[column] = values[source]
    if "email" in contact:
        contact["email"] = normalize_email(contact["email"])
        try:
            validate_email(contact["email"])
        except DjangoValidationError:
            row.problem("contact_email", "Enter a valid email address")
    if ErasedPerson.blocks(name, contact.get("email", "")):
        row.problem("contact_name", Constants.import_person_erased)
    row.contact = contact


def _check_profile(row: CheckedRow, name: str, text: str, definition) -> None:
    if definition is None:
        row.problem(name, f"{PROFILE_FIELDS[name]} is not in the field dictionary")
        return
    value = _as_number(text) if name == "probability" else text
    try:
        row.profile[name] = validate_field_value(definition, sales_rules.check_sales_value(definition.field_key, value))
    except ValidationErrors as error:
        for item in error.errors:
            messages = [message for found in item.values() for message in found] if isinstance(item, dict) else [item]
            for message in messages:
                row.problem(name, str(message).removeprefix(f"{definition.field_key}: "))


def _as_number(text: str):
    """'60' or '60%' as a number; anything else stays text, so the data type check names the problem."""
    try:
        number = Decimal(text.removesuffix("%").strip())
    except InvalidOperation:
        return text
    if not number.is_finite():
        return text
    return int(number) if number == number.to_integral_value() else float(number)


class Duplicates:
    """The websites and names already taken, by existing companies and then by the rows seen so far."""

    def __init__(self) -> None:
        self.websites: dict[str, dict] = {}
        self.names: dict[tuple[str, str | None], dict] = {}
        existing = Company.objects.filter(is_active=True).order_by("company_id")
        for company_id, domain, name, country in existing.values_list("company_id", "primary_domain", "normalized_name", "country_code"):
            self._remember(domain, name, country, {"companyId": company_id, "rowNumber": None})

    def check(self, row: CheckedRow, row_number: int) -> dict | None:
        """The likely duplicate of a row without errors, or None. The row is then remembered for the rows after it."""
        if row.errors:
            return None
        domain, name, country = row.company.get("primary_domain"), normalize_name(row.name), row.company.get("country_code")
        found = None
        if domain and domain in self.websites:
            found = {"reason": SAME_WEBSITE, **self.websites[domain]}
        elif name and (name, country) in self.names:
            found = {"reason": SAME_NAME_AND_COUNTRY, **self.names[(name, country)]}
        self._remember(domain, name, country, {"companyId": None, "rowNumber": row_number})
        return found

    def _remember(self, domain, name, country, holder: dict) -> None:
        if domain:
            self.websites.setdefault(domain, holder)
        if name:
            self.names.setdefault((name, country), holder)
