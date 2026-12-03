from django.core.management.base import BaseCommand, CommandError

from tradepilot_apps.companies.models import Company
from tradepilot_apps.research.agents.apollo import TITLES, enrich
from tradepilot_apps.research.providers import apollo


class Command(BaseCommand):
    help = (
        "Apollo for one company, without any other research. `--check` only tests the key with the free people search (0 credits). "
        "Otherwise it can spend credits: 1 for company data, 1 for job postings, 1 per person if people are switched on."
    )

    def add_arguments(self, parser) -> None:
        parser.add_argument("company_id", type=int, nargs="?")
        parser.add_argument("--check", action="store_true", help="Test the key with a free search; stores nothing")

    def handle(self, *args, company_id: int | None, check: bool, **options) -> None:
        client = apollo.build_apollo_client()
        if client is None:
            raise CommandError("Apollo is off: set APOLLO_API_KEY and enable the APOLLO provider in the admin site")
        if check:
            reply = apollo.logged_call(lambda: client.search_people("apollo.io", TITLES, per_page=1), label="apollo.people_search",
                                       run=None, step=None, guard=apollo.default_apollo_guard())
            self.stdout.write(f"Apollo free people search: {reply.outcome} (HTTP {reply.status_code}); 0 credits")
            return
        company = Company.objects.filter(pk=company_id, is_active=True).first()
        if company is None:
            raise CommandError("Give the id of an active company")
        before = apollo.credits_used_today()
        added = enrich(company)
        self.stdout.write(f"Evidence added: {added}. Credits used now: {apollo.credits_used_today() - before} (today {apollo.credits_used_today()}).")
