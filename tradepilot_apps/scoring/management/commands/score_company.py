from django.core.management.base import BaseCommand, CommandError

from tradepilot_apps.common.exceptions import BusinessRuleError, NotFoundError
from tradepilot_apps.scoring.services.scoring_engine import ScoringEngine


class Command(BaseCommand):
    help = (
        "Score one company under the ACTIVE scoring config and store the result (no model, no network, no cost). Each run "
        "stores a new score; earlier scores are kept. Needs an ACTIVE config, which an ADMIN approves in the admin site."
    )

    def add_arguments(self, parser) -> None:
        parser.add_argument("company_id", type=int)
        parser.add_argument("--run", type=int, default=None, help="Optional research run id to link the score to")

    def handle(self, *args, company_id: int, run: int | None, **options) -> None:
        try:
            score = ScoringEngine.score_company(company_id, research_run_id=run)
        except (BusinessRuleError, NotFoundError) as error:
            raise CommandError(str(error)) from error
        shown = score.overall_score if score.overall_score is not None else "none (not enough data)"
        self.stdout.write(f"Score {score.pk}: overall {shown}, tier {score.priority_tier or 'none'}, config v{score.config.version}")
        for component in score.components.order_by("dimension"):
            value = component.value if component.value is not None else "no data"
            self.stdout.write(f"  {component.dimension}: {value}")
        self.stdout.write(score.explanation)
