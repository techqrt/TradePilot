from datetime import datetime, timedelta, timezone
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError

from tradepilot.config import configurations
from tradepilot_apps.research.providers.pricing import dollars, prices_for
from tradepilot_apps.research.services.costs import (
    days_summary, format_table, month_start, month_to_date_searches, prompts_summary, run_cost, runs_summary,
)


class Command(BaseCommand):
    help = (
        "What research has cost: by day, by prompt and by run, and this month's grounded searches against the free allowance. "
        "Estimates at list price from the call log; the invoice is the truth."
    )

    def add_arguments(self, parser) -> None:
        parser.add_argument("--days", type=int, default=7, help="How many days back to report (default 7).")
        parser.add_argument("--run", type=int, help="Only the prompts of this run.")

    def handle(self, *args, days: int, run: int | None, **options) -> None:
        write = self.stdout.write
        if run is not None:
            cost = run_cost(run)
            if not cost.prompts:
                raise CommandError(f"No calls are recorded for run {run}")
            write(f"Run {run}:")
            for line in format_table(cost.prompts, cost.total_micros):
                write(line)
            return
        if days < 1:
            raise CommandError("--days must be 1 or more")
        since = datetime.now(timezone.utc) - timedelta(days=days)
        prompts = prompts_summary(since)
        write(f"Last {days} day(s):")
        if not prompts:
            write("  No research calls recorded.")
        else:
            write("By day:")
            for day, calls, micros in days_summary(since):
                write(f"  {day}  {str(calls).rjust(5)} calls  {dollars(micros)}")
            write("By prompt:")
            for line in format_table(prompts, sum(p.cost_micros for p in prompts)):
                write(line)
            write("By run (newest first):")
            for run_id, calls, micros in runs_summary(since)[:20]:
                write(f"  run {run_id}  {str(calls).rjust(4)} calls  {dollars(micros)}")
        self._allowance(write)

    @staticmethod
    def _allowance(write) -> None:
        used = month_to_date_searches()
        free = configurations.gemini_free_searches_per_month
        write(f"Grounded searches since {month_start():%Y-%m-%d}: {used} of {free} free this month.")
        prices = prices_for(configurations.gemini_model)
        if prices is None:
            write("  Search price unknown for this model, so the billable amount is not worked out.")
            return
        billable = max(used - free, 0)
        micros = int(Decimal(billable) * prices.per_thousand_searches * 1000)
        write(f"  Billable at list price: {billable} searches, about {dollars(micros)}.")
