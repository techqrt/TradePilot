from datetime import datetime, timezone

from django.test import TestCase

from tradepilot_apps.accounts.models import User, UserRole
from tradepilot_apps.companies.models import Company

# Obviously synthetic values for tests only.
PASSWORD = "correct-horse-battery-9"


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
