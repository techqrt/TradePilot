"""Reads an uploaded CSV or XLSX file into column names and rows of text. Only the first sheet of a workbook is read and the
first row names the columns. Nothing is interpreted here: every cell is kept as the text a person would see.

An XLSX file is a zip archive: its unpacked size is checked before it is opened, and openpyxl parses it with `defusedxml`
installed, which refuses the XML tricks that can exhaust memory."""

import csv
import io
import os
import zipfile
from datetime import date, datetime

from django.core.exceptions import ValidationError as DjangoValidationError
from openpyxl import load_workbook

from tradepilot.constants import Constants
from tradepilot_apps.common.exceptions import ValidationErrors
from tradepilot_apps.intake.validators import validate_upload

EXTENSIONS = (".csv", ".xlsx")
MAX_ROWS = 1000
MAX_COLUMNS = 100
MAX_COLUMN_NAME = 100
MAX_SCANNED_ROWS = 20000  # a sheet can declare a million formatted but empty rows
MAX_UNPACKED_BYTES = 50 * 1024 * 1024


def refuse(message: str) -> ValidationErrors:
    return ValidationErrors([{"file": [message]}])


def read_table(upload) -> tuple[list[str], list[tuple[int, list[str]]]]:
    """(column names, [(row number as the file counts it, cells)]). Empty rows are left out."""
    extension = os.path.splitext(upload.name or "")[1].lower()
    if extension not in EXTENSIONS:
        raise refuse(Constants.import_file_type)
    try:
        validate_upload(upload)
    except DjangoValidationError as error:
        raise refuse(error.messages[0]) from error
    upload.seek(0)
    return _shape(_csv_rows(upload) if extension == ".csv" else _xlsx_rows(upload))


def _csv_rows(upload) -> list[list[str]]:
    try:
        text = upload.read().decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise refuse(Constants.import_not_utf8) from error
    if "\x00" in text:
        raise refuse(Constants.import_unreadable)
    rows = []
    try:
        for row in csv.reader(io.StringIO(text, newline=""), strict=True):
            rows.append(row)
            if len(rows) > MAX_SCANNED_ROWS:
                raise refuse(Constants.import_too_many_rows)
    except csv.Error as error:
        raise refuse(Constants.import_unreadable) from error
    return rows


def _xlsx_rows(upload) -> list[list[str]]:
    try:
        with zipfile.ZipFile(upload) as archive:
            if sum(entry.file_size for entry in archive.infolist()) > MAX_UNPACKED_BYTES:
                raise refuse(Constants.import_unpacked_too_large)
        upload.seek(0)
        workbook = load_workbook(upload, read_only=True, data_only=True)
        try:
            sheet = workbook.worksheets[0]
            sheet.reset_dimensions()  # the size a file declares for its sheet is not always right
            rows = []
            for row in sheet.iter_rows(max_col=MAX_COLUMNS + 1):  # one past the limit, so too many columns shows
                rows.append([_text(cell) for cell in row])
                if len(rows) > MAX_SCANNED_ROWS:
                    raise refuse(Constants.import_too_many_rows)
            return rows
        finally:
            workbook.close()
    except ValidationErrors:
        raise
    except Exception as error:  # noqa: BLE001 - a damaged or hostile file can fail in many library-specific ways
        raise refuse(Constants.import_unreadable) from error


def _text(cell) -> str:
    value = cell.value
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, datetime):
        return value.date().isoformat() if value.time() == datetime.min.time() else value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (int, float)):
        if "%" in str(getattr(cell, "number_format", "") or ""):  # Excel stores 50% as 0.5
            return f"{_number(round(value * 100, 6))}%"
        return _number(value)
    return str(value)


def _number(value) -> str:
    return str(int(value)) if isinstance(value, float) and value.is_integer() else str(value)


def _shape(rows: list[list[str]]) -> tuple[list[str], list[tuple[int, list[str]]]]:
    header = rows[0] if rows else []
    if not any(cell.strip() for cell in header):
        raise refuse(Constants.import_no_header)
    data = [(number, row) for number, row in enumerate(rows[1:], start=2) if any(cell.strip() for cell in row)]
    if not data:
        raise refuse(Constants.import_no_rows)
    if len(data) > MAX_ROWS:
        raise refuse(Constants.import_too_many_rows)
    width = max(_used_width(row) for row in [header, *(row for _, row in data)])
    if width > MAX_COLUMNS:
        raise refuse(Constants.import_too_many_columns)
    columns = _column_names([*header, *[""] * width][:width])
    return columns, [(number, [*row, *[""] * width][:width]) for number, row in data]


def _used_width(row: list[str]) -> int:
    return max((index + 1 for index, cell in enumerate(row) if cell.strip()), default=0)


def _column_names(header: list[str]) -> list[str]:
    """Every column gets a name of its own: a blank one is numbered, a repeated one gets a suffix."""
    names: list[str] = []
    for index, cell in enumerate(header, start=1):
        base = " ".join(cell.split())[:MAX_COLUMN_NAME] or f"Column {index}"
        name, copy = base, 1
        while name in names:
            copy += 1
            name = f"{base} ({copy})"
        names.append(name)
    return names
