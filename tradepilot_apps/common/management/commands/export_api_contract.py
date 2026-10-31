from pathlib import Path

from django.core.management.base import BaseCommand

from tradepilot_apps.common.api_contract import render, splice

CONTRACT = Path(__file__).resolve().parents[4] / "docs" / "api-contract.md"


class Command(BaseCommand):
    help = "Rewrites the generated part of docs/api-contract.md from the live OpenAPI schema."

    def handle(self, *args, **options) -> None:
        CONTRACT.write_text(splice(CONTRACT.read_text(), render()))
        self.stdout.write(f"Updated {CONTRACT}")
