from django.core.management.base import BaseCommand, CommandError

from tradepilot_apps.companies.models import Company
from tradepilot_apps.notes_actions.services.suggestion_intake import SuggestionIntake
from tradepilot_apps.research.services.suggestion_source import ResearchSuggestionSource


class Command(BaseCommand):
    help = (
        "Turn one company's open conflicts, research gaps and Tanshu opportunities into suggestions (rules only: no model, no "
        "network, no cost). Safe to run again: a suggestion that already exists is left as it is. A person still accepts or "
        "dismisses each one; nothing becomes an action here."
    )

    def add_arguments(self, parser) -> None:
        parser.add_argument("company_id", type=int)

    def handle(self, *args, company_id: int, **options) -> None:
        if not Company.objects.filter(pk=company_id, is_active=True).exists():
            raise CommandError(f"No active company has id {company_id}")
        stored = SuggestionIntake.run(ResearchSuggestionSource(), company_id)
        new = [item for item in stored if item.created]
        self.stdout.write(f"{len(stored)} proposed: {len(new)} new, {len(stored) - len(new)} already stored, "
                          f"{sum(1 for item in new if item.held_back)} held back as research gaps (identity or evidence missing).")
        for item in new:
            self.stdout.write(f"  [{item.suggestion.suggestion_type}] {item.suggestion.title}")
