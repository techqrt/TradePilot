from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from tradepilot_apps.common.exceptions import ValidationErrors
from tradepilot_apps.dictionary.loading import load_rows, read_rows


class Command(BaseCommand):
    help = (
        "Load the field dictionary from a CSV (see dictionary/data/field_dictionary_draft.csv). Safe to run "
        "again. New keys and DRAFT rows are written as DRAFT; APPROVED rows are never changed unless "
        "--new-version is given. This command never approves anything."
    )

    def add_arguments(self, parser) -> None:
        parser.add_argument("csv_path", type=Path)
        parser.add_argument(
            "--new-version", action="store_true",
            help="Where the file differs from an APPROVED row, create the next DRAFT version next to it.",
        )

    def handle(self, *args, csv_path: Path, new_version: bool, **options) -> None:
        if not csv_path.is_file():
            raise CommandError(f"File not found: {csv_path}")
        try:
            summary = load_rows(read_rows(csv_path), new_version=new_version)
        except ValidationErrors as error:
            raise CommandError("Nothing was loaded:\n  " + "\n  ".join(map(str, error.errors))) from error
        for line in summary.lines():
            self.stdout.write(line)
