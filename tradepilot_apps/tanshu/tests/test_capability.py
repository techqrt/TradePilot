from decimal import Decimal

from django.db import IntegrityError, transaction
from django.urls import reverse

from tradepilot_apps.common.exceptions import BusinessRuleError
from tradepilot_apps.evidence.tests.base import EvidenceTestCase
from tradepilot_apps.tanshu.models import TanshuCapability


class TanshuCapabilityTests(EvidenceTestCase):
    def make(self, **fields) -> TanshuCapability:
        return TanshuCapability.objects.create(**{
            "category": "Home textiles", "product_name": "Cotton throw", "created_by": self.admin, **fields})

    def test_the_catalogue_starts_empty_and_defaults_leave_things_unknown(self) -> None:
        self.assertEqual(TanshuCapability.objects.count(), 0)
        row = self.make()
        self.assertEqual((row.materials, row.target_markets, row.certifications, row.is_active), ([], [], [], True))
        for column in ("moq_min", "moq_max", "price_min", "price_max", "price_currency", "lead_time_days"):
            self.assertIsNone(getattr(row, column), column)

    def test_text_is_trimmed_and_the_currency_is_upper_case(self) -> None:
        row = self.make(category="  Kitchen ", product_name=" Pan ", price_min=Decimal("1.5"), price_currency=" usd ")
        self.assertEqual((row.category, row.product_name, row.price_currency), ("Kitchen", "Pan", "USD"))

    def test_lists_are_trimmed_and_deduplicated_and_must_be_text(self) -> None:
        row = self.make(materials=[" Cotton ", "cotton", "", "Linen"])
        self.assertEqual(row.materials, ["Cotton", "Linen"])
        for bad in ("cotton", [1, 2], [["x"]], {"a": 1}):
            with self.subTest(bad=bad), self.assertRaises(BusinessRuleError):
                self.make(certifications=bad)
        self.assertEqual(self.make(target_markets=None).target_markets, [])

    def test_the_order_quantity_range_must_be_ordered(self) -> None:
        self.make(moq_min=100, moq_max=100)
        self.make(moq_min=100)
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make(moq_min=200, moq_max=100)

    def test_the_price_range_must_be_ordered_and_not_negative(self) -> None:
        self.make(price_min=Decimal("1"), price_max=Decimal("2"), price_currency="EUR")
        for fields in ({"price_min": Decimal("3"), "price_max": Decimal("2")}, {"price_min": Decimal("-1")}, {"price_max": Decimal("-1")}):
            with self.subTest(fields=fields), self.assertRaises(IntegrityError), transaction.atomic():
                self.make(price_currency="EUR", **fields)

    def test_a_price_needs_a_currency_and_a_currency_has_three_letters(self) -> None:
        for fields in ({"price_min": Decimal("1")}, {"price_max": Decimal("1")}):
            with self.subTest(fields=fields), self.assertRaises(IntegrityError), transaction.atomic():
                self.make(**fields)
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make(price_currency="US")
        self.assertIsNone(self.make(price_currency=" ").price_currency)

    def test_numbers_cannot_be_negative(self) -> None:
        for column in ("moq_min", "moq_max", "lead_time_days"):
            with self.subTest(column=column), self.assertRaises(IntegrityError), transaction.atomic():
                self.make(**{column: -1})

    def test_the_admin_stamps_the_creator_and_never_deletes(self) -> None:
        self.client.force_login(self.admin)
        response = self.client.post(reverse("admin:tanshu_tanshucapability_add"), {
            "category": "Kitchen", "product_name": "Pan", "materials": "[]", "target_markets": "[]", "certifications": "[]",
            "description": "", "differentiators": "", "is_active": "on"})
        self.assertEqual(response.status_code, 302, getattr(response, "context", None) and response.context["adminform"].form.errors)
        row = TanshuCapability.objects.get()
        self.assertEqual(row.created_by, self.admin)
        self.assertEqual(self.client.get(reverse("admin:tanshu_tanshucapability_delete", args=[row.pk])).status_code, 403)
