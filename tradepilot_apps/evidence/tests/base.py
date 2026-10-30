from django.test import TestCase

from tradepilot_apps.accounts.models import User, UserRole
from tradepilot_apps.companies.models import Company
from tradepilot_apps.dictionary.models import Cardinality, DataType, OwnerType
from tradepilot_apps.evidence.tests.factories import make_definition

# Obviously synthetic credentials for tests only.
PASSWORD = "correct-horse-battery-9"


class EvidenceTestCase(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin = User.objects.create_user("admin@example.com", PASSWORD, name="Admin", role=UserRole.ADMIN)
        cls.manager = User.objects.create_user("manager@example.com", PASSWORD, name="Manager", role=UserRole.MANAGER)
        cls.sales = User.objects.create_user("sales@example.com", PASSWORD, name="Sales")
        cls.other_sales = User.objects.create_user("other.sales@example.com", PASSWORD, name="Other Sales")
        cls.company = Company.create("Example Co", cls.admin.pk)
        # A researched text field that needs three independent source categories for VERIFIED.
        cls.model_field = make_definition("company.business_model", min_source_categories=3)
        cls.status_field = make_definition("company.status")
        cls.marketplaces = make_definition("channels.marketplaces", data_type=DataType.LIST, cardinality=Cardinality.MANY)
        cls.stage = make_definition("internal.opportunity_stage", owner_type=OwnerType.SALES)
        cls.last_contact = make_definition("internal.last_contact_date", owner_type=OwnerType.DERIVED, allow_user_entry=False)
        cls.client_id = make_definition("internal.client_id", owner_type=OwnerType.SYSTEM, allow_user_entry=False)
        cls.sales_owner = make_definition("internal.sales_owner", owner_type=OwnerType.SALES)
        cls.size = make_definition("company.size_band", data_type=DataType.ENUM, enum_values=["SMALL", "MEDIUM", "LARGE"])
        cls.employees = make_definition("company.employees", data_type=DataType.NUMBER, allow_user_entry=False)
