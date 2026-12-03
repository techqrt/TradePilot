import time

from django.core.management.base import BaseCommand, CommandError

from tradepilot_apps.companies.models import CompanyLegalEntity, LegalEntityRegistryPage
from tradepilot_apps.companies.models.company_legal_entity import LinkType
from tradepilot_apps.research.providers import gleif
from tradepilot_apps.research.services.gleif_details import GleifDetails


class Command(BaseCommand):
    help = (
        "Read everything GLEIF holds about a company's legal entities and wait until it is complete (free; kept under GLEIF's rate "
        "limit). Needs GLEIF switched on and the entities already linked by an identity step."
    )

    def add_arguments(self, parser) -> None:
        parser.add_argument("company_id", type=int)
        parser.add_argument("--entity", type=int, default=None, help="One legal entity id; default: the primary, else the only linked one")
        parser.add_argument("--refresh", action="store_true", help="Read everything again")

    def handle(self, *args, company_id: int, entity: int | None, refresh: bool, **options) -> None:
        if gleif.build_gleif_client() is None:
            raise CommandError("GLEIF is off: set an https GLEIF_BASE_URL and enable the GLEIF provider")
        links = CompanyLegalEntity.objects.filter(company_id=company_id).exclude(link_type=LinkType.REJECTED)
        if entity is not None:
            links = links.filter(legal_entity_id=entity)
        elif links.filter(link_type=LinkType.PRIMARY).exists():
            links = links.filter(link_type=LinkType.PRIMARY)
        ids = list(links.values_list("legal_entity_id", flat=True))
        if len(ids) != 1:
            raise CommandError(f"Say which entity with --entity: this company has {len(ids)} usable links ({ids})")
        if refresh:
            LegalEntityRegistryPage.objects.filter(legal_entity_id=ids[0]).delete()
        while (wait := GleifDetails.run(company_id, ids[0])) is not None:
            self.stdout.write(f"  more to read; waiting {wait}s")
            time.sleep(wait)
        for page in LegalEntityRegistryPage.objects.filter(legal_entity_id=ids[0]).defer("payload"):
            self.stdout.write(f"  {page.dataset} page {page.page_number}: {page.row_count} of {page.total_rows}")
