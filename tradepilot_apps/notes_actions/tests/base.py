from datetime import datetime, timedelta, timezone

from tradepilot_apps.companies.models import Company, Contact
from tradepilot_apps.evidence.tests.base import EvidenceTestCase

DUE = datetime(2030, 1, 1, 9, tzinfo=timezone.utc)
EARLIER = datetime(2020, 1, 1, 9, tzinfo=timezone.utc)
HOUR = timedelta(hours=1)


class NotesActionsTestCase(EvidenceTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.contact = Contact.create(cls.company.pk, "Pat Example", cls.admin.pk)
        cls.other_company = Company.create("Other Co", cls.admin.pk)
        cls.other_contact = Contact.create(cls.other_company.pk, "Sam Example", cls.admin.pk)
