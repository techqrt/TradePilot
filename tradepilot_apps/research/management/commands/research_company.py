import time

from django.core.management.base import BaseCommand, CommandError

from tradepilot.config import configurations
from tradepilot_apps.accounts.models import User, UserRole
from tradepilot_apps.common.exceptions import BusinessRuleError
from tradepilot_apps.companies.models import Company
from tradepilot_apps.evidence.models import EvidenceClaim
from tradepilot_apps.research.agents.identity import FIELD_KEYS
from tradepilot_apps.research.models import ACTIVE_STATUSES, ResearchGap, ResearchRun, StepStatus
from tradepilot_apps.research.providers.gateway import ResearchGateway, build_provider
from tradepilot_apps.research.services.handlers import planned_agents
from tradepilot_apps.research.services.costs import format_table, run_cost
from tradepilot_apps.research.services.queue import InMemoryRunQueue, use_run_queue
from tradepilot_apps.research.services.runner import StepRunner
from tradepilot_apps.research.services.runs import ResearchRuns

MAX_WAIT_ROUNDS = 12


class Command(BaseCommand):
    help = (
        "Research ONE company now, in this process, with the real provider, and print what happened: steps, calls, what was "
        "found, the gaps and an estimated cost. For testing prompts and the flow. Does not need the queue, a worker or the "
        "ADMIN 'enabled' switch; it does need GEMINI_API_KEY and GEMINI_MODEL, and the daily run caps still apply."
    )

    def add_arguments(self, parser) -> None:
        parser.add_argument("company_id", type=int)
        parser.add_argument("--user-email", help="Who the run is requested by. Default: the first active ADMIN.")
        parser.add_argument("--max-grounded", type=int, help="Grounded (paid) searches allowed for this run. Default from settings.")
        parser.add_argument(
            "--continue-despite-identity", metavar="REASON",
            help="Let the run go on to the next steps although the identity is below the threshold (one website alone can never reach "
                 "it). The reason is kept on the run. Without it the run stops after the identity step.",
        )

    def handle(self, *args, company_id: int, user_email: str | None, max_grounded: int | None, continue_despite_identity: str | None, **options) -> None:
        try:
            build_provider()
        except BusinessRuleError as error:
            raise CommandError(str(error)) from error
        company = Company.objects.filter(pk=company_id, is_active=True).first()
        if company is None:
            raise CommandError(f"No active company has id {company_id}")
        missing = [key for key in FIELD_KEYS if key not in self._loaded_keys()]
        if missing:
            raise CommandError(
                "The field dictionary is not loaded (missing: " + ", ".join(missing) + "). Load it first:\n"
                "  python manage.py load_field_dictionary tradepilot_apps/dictionary/data/field_dictionary_draft.csv"
            )
        if not planned_agents():
            raise CommandError("No research step is registered")
        user = self._user(user_email)
        queue = InMemoryRunQueue()
        use_run_queue(queue)
        started = time.time()
        try:
            reason = (continue_despite_identity or "").strip()
            if continue_despite_identity is not None and not reason:
                raise CommandError("--continue-despite-identity needs a reason")
            run = ResearchRuns.start(company.pk, user.pk, identity_override_reason=reason or None)
            if run is None:
                raise CommandError("No run was started (a daily cap is reached, or the company is not active). See the log.")
            if reason and not run.identity_override_reason:  # a run left over from before: record the reason on it
                ResearchRun.objects.filter(pk=run.pk, status__in=ACTIVE_STATUSES).update(identity_override_reason=reason)
            if max_grounded is not None:
                ResearchRun.objects.filter(pk=run.pk, status__in=ACTIVE_STATUSES).update(max_grounded_queries=max_grounded)
            for step in run.steps.filter(status=StepStatus.READY):  # a run left over from before: send its ready step again
                if (step.step_id, "research_interactive") not in queue.sent:
                    queue.sent.append((step.step_id, "research_interactive"))
            self._drain(queue)
        finally:
            use_run_queue(None)
        self._report(Company.objects.get(pk=company.pk), ResearchRun.objects.get(pk=run.pk), started)

    @staticmethod
    def _loaded_keys() -> set[str]:
        from tradepilot_apps.dictionary.models import FieldDefinition

        return {key for key in FIELD_KEYS if FieldDefinition.get_live(key) is not None}

    @staticmethod
    def _user(email: str | None) -> User:
        users = User.objects.filter(is_active=True)
        user = users.filter(email__iexact=email).first() if email else users.filter(role=UserRole.ADMIN).order_by("user_id").first()
        if user is None:
            raise CommandError("No such active user" if email else "There is no active ADMIN; pass --user-email")
        return user

    def _drain(self, queue: InMemoryRunQueue) -> None:
        runner = StepRunner(ResearchGateway(require_enabled=False))
        waited = 0
        while queue.sent:
            step_id, _ = queue.sent.pop(0)
            outcome = runner.run(step_id)
            if outcome.retry_after is not None:
                waited += 1
                if waited > MAX_WAIT_ROUNDS:
                    raise CommandError("The provider kept holding the run back; stopped waiting. Try again later.")
                wait = min(outcome.retry_after, 70)
                self.stdout.write(f"  held back by the limiter or an error; waiting {wait} s (attempt {waited})")
                time.sleep(wait)
                queue.sent.append((step_id, "research_interactive"))

    # ---- report ----

    def _report(self, company: Company, run: ResearchRun, started: float) -> None:
        write = self.stdout.write
        write("")
        write(f"Company {company.pk}: {company.display_name}")
        write(f"Run {run.run_id}: {run.status}" + (f" ({run.stop_reason})" if run.stop_reason else ""))
        write(f"Identity confidence: {company.identity_confidence if company.identity_confidence is not None else 'not set'} "
              f"(needs {configurations.identity_confidence_threshold})")
        if run.identity_override_reason:
            write(f"Continued past the identity check on a person's reason: {run.identity_override_reason}")
        write("Steps:")
        for step in run.steps.all():
            write(f"  {step.position}. {step.agent_type}: {step.status}, attempts {step.attempts}, calls {step.queries_used}"
                  + (f", failure {step.failure_code}" if step.failure_code else ""))
        write(f"Calls used: {run.queries_used} of {run.max_source_queries} (grounded searches {run.grounded_queries_used} of {run.max_grounded_queries})")
        claims = EvidenceClaim.objects.filter(research_run=run).select_related("field_definition", "source").order_by("claim_id")
        write(f"Found ({claims.count()} claims):")
        for claim in claims:
            value = str(claim.value)
            write(f"  {claim.field_definition.field_key} = {value[:80]}  [{claim.verification_status}] {claim.source.url if claim.source else ''}")
            write(f"      quote: {claim.supporting_evidence[:100]}")
        gaps = ResearchGap.objects.filter(company=company, status="OPEN")
        write(f"Open gaps ({gaps.count()}):")
        for gap in gaps:
            write(f"  {gap.field_definition.field_key if gap.field_definition else 'company'}: {gap.reason}: {gap.description[:110]}")
        cost = run_cost(run.run_id)
        write("Cost of each prompt (estimated at list price, before any free allowance):")
        for line in format_table(cost.prompts, cost.total_micros):
            write(line)
        if cost.unpriced_calls:
            write(f"  WARNING: {cost.unpriced_calls} paid call(s) used a model with no known price and show as $0. "
                  "Set GEMINI_PRICE_INPUT_PER_MILLION, GEMINI_PRICE_OUTPUT_PER_MILLION and GEMINI_PRICE_PER_THOUSAND_SEARCHES.")
