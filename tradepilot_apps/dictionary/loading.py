import csv
from dataclasses import dataclass, field
from pathlib import Path

from django.db import transaction

from tradepilot_apps.common.exceptions import ValidationErrors
from tradepilot_apps.common.models import FieldModule
from tradepilot_apps.dictionary.models import CONTENT_FIELDS, Cardinality, DataType, DictionaryStatus, FieldDefinition, OwnerType

REQUIRED_COLUMNS = {
    "field_key", "label", "module", "ui_group", "data_type", "cardinality", "owner_type", "allow_user_entry",
    "dictionary_status", "notes",
}
TRUE_VALUES, FALSE_VALUES = {"true", "yes", "1"}, {"false", "no", "0"}


@dataclass
class LoadSummary:
    added: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)
    new_versions: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    refused: list[str] = field(default_factory=list)

    def lines(self) -> list[str]:
        return [
            f"added: {len(self.added)}", f"changed (DRAFT rows updated): {len(self.changed)}",
            f"new versions (DRAFT created next to an APPROVED row): {len(self.new_versions)}",
            f"unchanged: {len(self.unchanged)}", f"refused (APPROVED, pass --new-version): {len(self.refused)}",
        ]


def read_rows(path: Path) -> list[dict]:
    """Reads and validates the CSV. Raises ValidationErrors listing every problem found."""
    with open(path, newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        missing = REQUIRED_COLUMNS - set(reader.fieldnames or [])
        if missing:
            raise ValidationErrors([f"missing columns: {', '.join(sorted(missing))}"])
        rows, problems, seen = [], [], set()
        for number, raw in enumerate(reader, start=1):
            if (raw.get("dictionary_status") or "").strip().upper() == DictionaryStatus.DEPRECATED:
                continue  # a retired field keeps its line, so every other row keeps its sort_order, but is never loaded
            try:
                row = _parse_row(raw, sort_order=number)
            except ValueError as error:
                problems.append(f"row {number} ({raw.get('field_key', '?')}): {error}")
                continue
            if row["field_key"] in seen:
                problems.append(f"row {number}: duplicate field_key {row['field_key']}")
            seen.add(row["field_key"])
            rows.append(row)
    if problems:
        raise ValidationErrors(problems)
    return rows


def _parse_row(raw: dict, sort_order: int) -> dict:
    status = (raw["dictionary_status"] or "").strip().upper()
    if status != DictionaryStatus.DRAFT:
        raise ValueError(f"dictionary_status must be DRAFT (the loader never approves), got {status or 'empty'}")
    enum_text = (raw.get("enum_values") or "").strip()
    row = {
        "field_key": (raw["field_key"] or "").strip(),
        "label": (raw["label"] or "").strip(),
        "module": _choice(raw["module"], FieldModule, "module"),
        "ui_group": (raw["ui_group"] or "").strip() or None,
        "data_type": _choice(raw["data_type"], DataType, "data_type"),
        "cardinality": _choice(raw["cardinality"], Cardinality, "cardinality"),
        "owner_type": _choice(raw["owner_type"], OwnerType, "owner_type"),
        "allow_user_entry": _boolean(raw["allow_user_entry"]),
        "enum_values": [item.strip() for item in enum_text.split("|") if item.strip()] or None,
        "description": (raw["notes"] or "").strip(),
        "sort_order": sort_order,
    }
    minimum = (raw.get("min_source_categories") or "").strip()
    if minimum:  # optional column: blank means "leave the stored value alone"
        if not minimum.isdigit() or not 1 <= int(minimum) <= 12:
            raise ValueError(f"min_source_categories '{minimum}' must be a whole number from 1 to 12")
        row["min_source_categories"] = int(minimum)
    if not row["field_key"] or not row["label"]:
        raise ValueError("field_key and label are required")
    if row["data_type"] == DataType.ENUM and not row["enum_values"]:
        raise ValueError("an ENUM field needs enum_values")
    if row["data_type"] != DataType.ENUM and row["enum_values"]:
        raise ValueError("enum_values is only for ENUM fields")
    if row["owner_type"] in (OwnerType.DERIVED, OwnerType.SYSTEM) and row["allow_user_entry"]:
        raise ValueError("a DERIVED or SYSTEM field cannot allow user entry")
    return row


def _choice(value: str, choices, name: str) -> str:
    text = (value or "").strip().upper()
    if text not in choices.values:
        raise ValueError(f"{name} '{text}' is not one of {', '.join(choices.values)}")
    return text


def _boolean(value: str) -> bool:
    text = (value or "").strip().lower()
    if text in TRUE_VALUES:
        return True
    if text in FALSE_VALUES:
        return False
    raise ValueError(f"allow_user_entry '{text}' must be true or false")


def load_rows(rows: list[dict], new_version: bool = False) -> LoadSummary:
    """Idempotent upsert by field_key, all or nothing.

    A missing key is added as a DRAFT. A DRAFT row is updated in place. An APPROVED row is never changed: if the
    file differs from it, the load is refused unless `new_version` is set, which creates the next DRAFT version.
    Nothing is ever approved here; approval is a person's decision.
    """
    summary = LoadSummary()
    with transaction.atomic():
        for row in rows:
            _apply_row(row, new_version, summary)
        if summary.refused:
            raise ValidationErrors([
                f"{key} is APPROVED and the file differs; run with --new-version to create a new DRAFT version"
                for key in summary.refused
            ])
    return summary


def _apply_row(row: dict, new_version: bool, summary: LoadSummary) -> None:
    key = row["field_key"]
    live = FieldDefinition.get_live(key)
    if live is None:
        FieldDefinition.objects.create(dictionary_status=DictionaryStatus.DRAFT, **row)
        summary.added.append(key)
        return
    content = {name: row[name] for name in CONTENT_FIELDS if name in row}
    differs = any(getattr(live, name) != value for name, value in content.items())
    if not differs:
        summary.unchanged.append(key)
    elif live.dictionary_status == DictionaryStatus.DRAFT:
        for name, value in content.items():
            setattr(live, name, value)
        live.save()
        summary.changed.append(key)
    elif new_version:
        draft = FieldDefinition.objects.filter(field_key=key, dictionary_status=DictionaryStatus.DRAFT).first()
        if draft is None:
            FieldDefinition.new_draft_version(key, content)
        else:
            for name, value in content.items():
                setattr(draft, name, value)
            draft.save()
        summary.new_versions.append(key)
    else:
        summary.refused.append(key)
