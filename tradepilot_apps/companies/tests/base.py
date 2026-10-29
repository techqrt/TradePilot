from datetime import datetime, timezone

from django.test import TestCase

from tradepilot_apps.accounts.models import User, UserRole
from tradepilot_apps.companies.models import Company

# Obviously synthetic values for tests only.
PASSWORD = "correct-horse-battery-9"


class StubClaims:
    """Stands in for the evidence-claim relation, which only exists from slice S4 on."""

    def __init__(self, rows: list[dict]) -> None:
        self.rows = rows

    def filter(self, **criteria) -> "StubClaims":
        return StubClaims([row for row in self.rows if all(row.get(key) == value for key, value in criteria.items())])

    def exists(self) -> bool:
        return bool(self.rows)


VERIFIED_CLAIM = {"verification_status": "VERIFIED", "evidence_scope": "NOT_APPLICABLE"}
VERIFIED_PHYSICAL_CLAIM = {"verification_status": "VERIFIED", "evidence_scope": "PHYSICAL_STORE"}
VERIFIED_ONLINE_CLAIM = {"verification_status": "VERIFIED", "evidence_scope": "ONLINE_LISTING"}
INFERRED_PHYSICAL_CLAIM = {"verification_status": "INFERRED", "evidence_scope": "PHYSICAL_STORE"}


def at(year: int, month: int, day: int) -> datetime:
    return datetime(year, month, day, 12, tzinfo=timezone.utc)


class CompaniesTestCase(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin = User.objects.create_user("admin@example.com", PASSWORD, name="Admin", role=UserRole.ADMIN)
        cls.sales = User.objects.create_user("sales@example.com", PASSWORD, name="Sales")

    @classmethod
    def make_company(cls, name: str = "Example Co", **fields) -> Company:
        return Company.create(name, cls.admin.pk, **fields)
