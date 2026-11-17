"""Cost reports, worked out from the `ProviderCallLog` rows (the single source of truth). Every number is an estimate at list
price (see `providers/pricing.py`); the invoice is the truth."""

from dataclasses import dataclass
from datetime import datetime, timezone

from django.db.models import Count, Min, Q, Sum
from django.db.models.functions import TruncDate

from tradepilot.config import configurations
from tradepilot_apps.research.models import CallKind, ProviderCallLog
from tradepilot_apps.research.providers.pricing import dollars


@dataclass(frozen=True)
class PromptCost:
    label: str
    kind: str
    calls: int
    tokens_in: int
    tokens_out: int
    searches: int
    cost_micros: int
    unpriced_calls: int  # paid calls whose model has no known price (their cost shows as 0)


@dataclass(frozen=True)
class RunCost:
    run_id: int
    prompts: list[PromptCost]

    @property
    def total_micros(self) -> int:
        return sum(prompt.cost_micros for prompt in self.prompts)

    @property
    def unpriced_calls(self) -> int:
        return sum(prompt.unpriced_calls for prompt in self.prompts)

    @property
    def searches(self) -> int:
        return sum(prompt.searches for prompt in self.prompts)


def _prompt_rows(queryset) -> list[PromptCost]:
    rows = (
        queryset.values("prompt_label", "kind")
        .annotate(
            calls=Count("pk"), sum_in=Sum("tokens_in"), sum_out=Sum("tokens_out"), sum_searches=Sum("searches"),
            sum_cost=Sum("cost_micros"), first_call=Min("call_id"),
            unpriced=Count("pk", filter=Q(is_priced=False) & ~Q(kind=CallKind.FETCH) & Q(tokens_in__isnull=False)),
        )
        .order_by("first_call")
    )
    return [
        PromptCost(row["prompt_label"] or "(no label)", row["kind"] or "?", row["calls"], row["sum_in"] or 0, row["sum_out"] or 0,
                   row["sum_searches"] or 0, row["sum_cost"] or 0, row["unpriced"])
        for row in rows
    ]


def run_cost(run_id: int) -> RunCost:
    """Every call of one run, grouped by prompt label (in the order the prompts were first used)."""
    return RunCost(run_id, _prompt_rows(ProviderCallLog.objects.filter(run_id=run_id)))


def month_start(now: datetime | None = None) -> datetime:
    now = now or datetime.now(timezone.utc)
    return datetime(now.year, now.month, 1, tzinfo=timezone.utc)


def month_to_date_searches(now: datetime | None = None) -> int:
    """Grounded searches since the first of this month (UTC): what Google's monthly free allowance is measured against."""
    total = ProviderCallLog.objects.filter(kind=CallKind.SEARCH, created_at__gte=month_start(now)).aggregate(total=Sum("searches"))["total"]
    return total or 0


def billable_search_micros(searches: int, price_per_thousand_micros_per_search: int) -> int:
    free = configurations.gemini_free_searches_per_month
    return max(searches - free, 0) * price_per_thousand_micros_per_search


def days_summary(since: datetime) -> list[tuple[object, int, int]]:
    """(day, calls, cost in micro-dollars) for each day since `since`, oldest first."""
    rows = (
        ProviderCallLog.objects.filter(created_at__gte=since).exclude(kind="")
        .annotate(day=TruncDate("created_at")).values("day").annotate(calls=Count("pk"), sum_cost=Sum("cost_micros")).order_by("day")
    )
    return [(row["day"], row["calls"], row["sum_cost"] or 0) for row in rows]


def prompts_summary(since: datetime) -> list[PromptCost]:
    return _prompt_rows(ProviderCallLog.objects.filter(created_at__gte=since).exclude(kind=""))


def runs_summary(since: datetime) -> list[tuple[int, int, int]]:
    """(run id, calls, cost) for each run with calls since `since`, newest first."""
    rows = (
        ProviderCallLog.objects.filter(created_at__gte=since, run__isnull=False).values("run_id")
        .annotate(calls=Count("pk"), sum_cost=Sum("cost_micros")).order_by("-run_id")
    )
    return [(row["run_id"], row["calls"], row["sum_cost"] or 0) for row in rows]


def format_table(prompts: list[PromptCost], total_micros: int) -> list[str]:
    """The per-prompt table printed by the commands."""
    width = max([len(p.label) for p in prompts] + [6])
    lines = [f"  {'prompt'.ljust(width)}  kind    calls  tokens in/out    searches  cost"]
    for prompt in prompts:
        tokens = "-" if prompt.kind == CallKind.FETCH else f"{prompt.tokens_in} / {prompt.tokens_out}"
        lines.append(f"  {prompt.label.ljust(width)}  {prompt.kind.ljust(6)}  {str(prompt.calls).rjust(5)}  {tokens.ljust(15)}  "
                     f"{str(prompt.searches).rjust(8)}  {dollars(prompt.cost_micros)}")
    lines.append(f"  {'TOTAL'.ljust(width)}  {' ' * 6}  {str(sum(p.calls for p in prompts)).rjust(5)}  "
                 f"{(str(sum(p.tokens_in for p in prompts)) + ' / ' + str(sum(p.tokens_out for p in prompts))).ljust(15)}  "
                 f"{str(sum(p.searches for p in prompts)).rjust(8)}  {dollars(total_micros)}")
    return lines
