import csv
import tempfile
from collections import Counter
from io import StringIO
from pathlib import Path

from django.core.management import CommandError, call_command
from django.test import TestCase

from tradepilot_apps.accounts.models import User, UserRole
from tradepilot_apps.dictionary.models import DictionaryStatus, FieldDefinition

DRAFT_CSV = Path(__file__).resolve().parents[1] / "data" / "field_dictionary_draft.csv"
HEADER = ["field_key", "label", "module", "ui_group", "data_type", "cardinality", "enum_values", "owner_type",
          "allow_user_entry", "dictionary_status", "notes"]


def row(**overrides) -> dict:
    values = {"field_key": "company.example", "label": "Example", "module": "COMPANY_PROFILE", "ui_group": "Basics",
              "data_type": "TEXT", "cardinality": "ONE", "enum_values": "", "owner_type": "RESEARCH",
              "allow_user_entry": "true", "dictionary_status": "DRAFT", "notes": "a note"}
    values.update(overrides)
    return values


class LoaderTestCase(TestCase):
    def setUp(self) -> None:
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.admin = User.objects.create_user("admin@example.com", "correct-horse-battery-9", name="Admin", role=UserRole.ADMIN)

    def write(self, rows: list[dict], name: str = "dictionary.csv") -> Path:
        path = Path(self.folder.name) / name
        with open(path, "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=HEADER)
            writer.writeheader()
            writer.writerows(rows)
        return path

    def load(self, path: Path, *args) -> str:
        out = StringIO()
        call_command("load_field_dictionary", str(path), *args, stdout=out)
        return out.getvalue()


class RealDraftTests(LoaderTestCase):
    def test_the_draft_file_loads_173_draft_rows_and_approves_none(self) -> None:
        output = self.load(DRAFT_CSV)
        self.assertIn("added: 173", output)
        self.assertEqual(FieldDefinition.objects.count(), 173)
        self.assertEqual(FieldDefinition.objects.exclude(dictionary_status=DictionaryStatus.DRAFT).count(), 0)
        self.assertEqual(FieldDefinition.objects.filter(approved_by__isnull=False).count(), 0)

    def test_ownership_and_shape_match_the_proposal(self) -> None:
        self.load(DRAFT_CSV)
        owners = Counter(FieldDefinition.objects.values_list("owner_type", flat=True))
        self.assertEqual(dict(owners), {"RESEARCH": 110, "DERIVED": 30, "SALES": 32, "SYSTEM": 1})
        self.assertEqual(FieldDefinition.objects.filter(cardinality="MANY").count(), 26)
        self.assertFalse(FieldDefinition.objects.filter(owner_type__in=["DERIVED", "SYSTEM"], allow_user_entry=True).exists())
        lead = FieldDefinition.objects.get(field_key="internal.lead_source")
        self.assertEqual((lead.owner_type, lead.allow_user_entry, lead.data_type, lead.enum_values),
                         ("SALES", True, "ENUM", ["IMPORT", "MANUAL_ENTRY", "RESEARCH", "TRADE_FAIR", "REFERRAL", "OTHER"]))
        band = FieldDefinition.objects.get(field_key="company.employee_band")
        self.assertEqual((band.owner_type, band.allow_user_entry, band.data_type, band.cardinality, band.enum_values),
                         ("RESEARCH", True, "ENUM", "ONE", ["1-10", "11-50", "51-200", "201-500", "501-1000", "1001-5000", "5001-10000", "10001+"]))
        seniority = FieldDefinition.objects.get(field_key="people.decision_maker_seniority")
        self.assertEqual(seniority.enum_values, ["C_LEVEL", "VP", "DIRECTOR", "MANAGER", "OTHER"])
        self.assertEqual(FieldDefinition.objects.get(field_key="identity.website_domain").data_type, "URL")

    def test_recommendation_fields_are_written_by_people_unless_research_fills_them(self) -> None:
        self.load(DRAFT_CSV)
        owner = dict(FieldDefinition.objects.filter(field_key__startswith="opportunity.").values_list("field_key", "owner_type"))
        # The news step fills these six from cited pages, and the scoring engine reads four more as inputs.
        researched = {"urgency_buying_timing", "key_customer_pain_point", "expected_moq", "estimated_order_size",
                      "private_label_opportunity", "oem_opportunity", "likely_annual_purchase_potential",
                      "product_customer_fit", "products_we_can_supply", "recommended_price_position"}
        for name in researched:
            self.assertEqual(owner[f"opportunity.{name}"], "RESEARCH", name)
        written_by_people = [key for key, kind in owner.items() if kind == "SALES"]
        self.assertEqual(len(written_by_people), 21)
        self.assertIn("opportunity.recommended_offer", written_by_people)
        self.assertFalse(FieldDefinition.objects.filter(owner_type="SALES", allow_user_entry=False).exists())

    def test_loading_twice_changes_nothing(self) -> None:
        self.load(DRAFT_CSV)
        stamps = dict(FieldDefinition.objects.values_list("pk", "updated_at"))
        output = self.load(DRAFT_CSV)
        self.assertIn("added: 0", output)
        self.assertIn("unchanged: 173", output)
        self.assertEqual(dict(FieldDefinition.objects.values_list("pk", "updated_at")), stamps)

    def test_row_order_becomes_sort_order(self) -> None:
        self.load(DRAFT_CSV)
        first = FieldDefinition.objects.order_by("sort_order").first()
        self.assertEqual((first.sort_order, first.field_key), (1, "internal.client_id"))

    def test_sales_owned_and_derived_fields_are_marked_so_in_the_dictionary(self) -> None:
        self.load(DRAFT_CSV)
        sales = set(FieldDefinition.objects.filter(owner_type="SALES").values_list("label", flat=True))
        self.assertIn("Opportunity Stage", sales)
        self.assertIn("Sales Owner", sales)
        derived = set(FieldDefinition.objects.filter(owner_type="DERIVED").values_list("label", flat=True))
        self.assertIn("Next Follow-Up Date", derived)
        self.assertIn("Opportunity Score", derived)


class DraftUpdateTests(LoaderTestCase):
    def test_a_changed_draft_row_is_updated_in_place(self) -> None:
        self.load(self.write([row()]))
        output = self.load(self.write([row(label="Renamed", data_type="LONG_TEXT")]))
        self.assertIn("changed (DRAFT rows updated): 1", output)
        definition = FieldDefinition.objects.get(field_key="company.example")
        self.assertEqual((definition.label, definition.data_type, definition.version), ("Renamed", "LONG_TEXT", 1))

    def test_the_draft_asks_for_more_source_categories_only_where_a_buyer_would_check(self) -> None:
        self.load(DRAFT_CSV)
        counts = Counter(FieldDefinition.objects.values_list("min_source_categories", flat=True))
        self.assertEqual(counts, Counter({1: 168, 2: 4, 3: 1}))
        self.assertEqual(
            set(FieldDefinition.objects.filter(min_source_categories=2).values_list("field_key", flat=True)),
            {"company.business_type", "company.estimated_annual_revenue", "people.decision_maker_public_email", "company.employee_band"},
        )
        self.assertEqual(FieldDefinition.objects.get(field_key="company.business_model").min_source_categories, 3)
        # GLEIF is the official registry and usually the only source of these, so one category is enough (pending #5).
        self.assertEqual(set(FieldDefinition.objects.filter(field_key__in=("identity.legal_name", "identity.lei", "identity.registration_number"))
                             .values_list("min_source_categories", flat=True)), {1})
        self.assertFalse(FieldDefinition.objects.filter(required_confidence__isnull=False).exists())

    def test_a_retired_row_is_never_loaded_and_the_rows_after_it_keep_their_place(self) -> None:
        self.load(self.write([row(), row(field_key="company.retired", label="Retired"), row(field_key="company.after", label="After")]))
        FieldDefinition.approve(FieldDefinition.objects.get(field_key="company.after").pk, self.admin)
        retired = FieldDefinition.objects.get(field_key="company.retired")
        FieldDefinition.approve(retired.pk, self.admin)
        FieldDefinition.objects.filter(pk=retired.pk).update(dictionary_status="DEPRECATED")
        output = self.load(self.write([row(), row(field_key="company.retired", label="Retired", dictionary_status="DEPRECATED"),
                                       row(field_key="company.after", label="After")]))
        self.assertIn("added: 0", output)
        self.assertIn("unchanged: 2", output)
        self.assertEqual(FieldDefinition.objects.filter(field_key="company.retired").count(), 1)
        self.assertEqual(FieldDefinition.objects.get(field_key="company.after").sort_order, 3)

    def test_a_bad_min_source_categories_is_refused(self) -> None:
        path = Path(self.folder.name) / "bad.csv"
        with open(path, "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=[*HEADER, "min_source_categories"])
            writer.writeheader()
            writer.writerow({**row(), "min_source_categories": "0"})
        with self.assertRaises(CommandError):
            self.load(path)

    def test_thresholds_set_by_the_business_survive_a_reload(self) -> None:
        self.load(self.write([row()]))
        FieldDefinition.objects.filter(field_key="company.example").update(min_source_categories=3, required_confidence=90)
        self.load(self.write([row(label="Renamed")]))
        definition = FieldDefinition.objects.get(field_key="company.example")
        self.assertEqual((definition.min_source_categories, definition.required_confidence), (3, 90))


class ApprovedRowTests(LoaderTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.load(self.write([row(), row(field_key="company.other", label="Other")]))
        FieldDefinition.approve(FieldDefinition.objects.get(field_key="company.example").pk, self.admin)

    def test_an_identical_file_is_fine_for_an_approved_row(self) -> None:
        output = self.load(self.write([row(), row(field_key="company.other", label="Other")]))
        self.assertIn("unchanged: 2", output)

    def test_a_different_file_is_refused_and_nothing_at_all_is_changed(self) -> None:
        path = self.write([row(label="Changed"), row(field_key="company.other", label="Other changed"), row(field_key="company.new", label="New")])
        with self.assertRaises(CommandError) as raised:
            self.load(path)
        self.assertIn("company.example", str(raised.exception))
        self.assertIn("--new-version", str(raised.exception))
        self.assertEqual(FieldDefinition.objects.get(field_key="company.example").label, "Example")
        self.assertEqual(FieldDefinition.objects.get(field_key="company.other").label, "Other")  # all or nothing
        self.assertFalse(FieldDefinition.objects.filter(field_key="company.new").exists())

    def test_new_version_creates_a_draft_beside_the_approved_row(self) -> None:
        output = self.load(self.write([row(label="Changed"), row(field_key="company.other", label="Other")]), "--new-version")
        self.assertIn("new versions (DRAFT created next to an APPROVED row): 1", output)
        approved = FieldDefinition.objects.get(field_key="company.example", version=1)
        draft = FieldDefinition.objects.get(field_key="company.example", version=2)
        self.assertEqual((approved.label, approved.dictionary_status), ("Example", "APPROVED"))
        self.assertEqual((draft.label, draft.dictionary_status), ("Changed", "DRAFT"))

    def test_running_new_version_again_updates_that_draft_instead_of_adding_another(self) -> None:
        self.load(self.write([row(label="Changed")]), "--new-version")
        self.load(self.write([row(label="Changed again")]), "--new-version")
        self.assertEqual(FieldDefinition.objects.filter(field_key="company.example").count(), 2)
        self.assertEqual(FieldDefinition.objects.get(field_key="company.example", version=2).label, "Changed again")


class RejectedFileTests(LoaderTestCase):
    def fails_with(self, rows: list[dict], text: str) -> None:
        with self.assertRaises(CommandError) as raised:
            self.load(self.write(rows))
        self.assertIn(text, str(raised.exception))
        self.assertEqual(FieldDefinition.objects.count(), 0)

    def test_the_loader_never_approves(self) -> None:
        self.fails_with([row(dictionary_status="APPROVED")], "never approves")

    def test_every_problem_is_reported_together(self) -> None:
        with self.assertRaises(CommandError) as raised:
            self.load(self.write([row(module="NOT_A_MODULE"), row(field_key="company.b", data_type="WRONG"),
                                  row(field_key="company.c", allow_user_entry="maybe")]))
        message = str(raised.exception)
        for fragment in ("module", "data_type", "allow_user_entry"):
            self.assertIn(fragment, message)

    def test_rule_violations(self) -> None:
        self.fails_with([row(data_type="ENUM", enum_values="")], "needs enum_values")
        self.fails_with([row(enum_values="A|B")], "only for ENUM")
        self.fails_with([row(owner_type="DERIVED", allow_user_entry="true")], "cannot allow user entry")
        self.fails_with([row(), row()], "duplicate field_key")
        self.fails_with([row(label="")], "required")

    def test_missing_columns_and_missing_file(self) -> None:
        path = Path(self.folder.name) / "bad.csv"
        path.write_text("field_key,label\ncompany.x,X\n", encoding="utf-8")
        with self.assertRaises(CommandError) as raised:
            self.load(path)
        self.assertIn("missing columns", str(raised.exception))
        with self.assertRaises(CommandError):
            self.load(Path(self.folder.name) / "nope.csv")

    def test_a_valid_enum_row_loads(self) -> None:
        self.load(self.write([row(data_type="ENUM", enum_values="LOW|HIGH")]))
        self.assertEqual(FieldDefinition.objects.get().enum_values, ["LOW", "HIGH"])
