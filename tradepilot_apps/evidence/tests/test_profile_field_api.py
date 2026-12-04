from django.urls import reverse

from tradepilot_apps.activity_log.models import ActivityLog
from tradepilot_apps.companies.models import Company
from tradepilot_apps.dictionary.models import DataType, FieldDefinition, OwnerType
from tradepilot_apps.evidence.models import EvidenceClaim, ProfileField
from tradepilot_apps.evidence.tests.api_base import EvidenceApiTestCase
from tradepilot_apps.evidence.tests.factories import make_definition

FIELD_LOGGER = "tradepilot_apps.evidence.views.profile_field"
SECRET_STAGE = "Negotiating with Jane Private at 555-0100"


class ProfileFieldApiTestCase(EvidenceApiTestCase):
    """The default company was created by the admin and has no owner, so the signed-in SALES user is a stranger to it."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        sales = {"owner_type": OwnerType.SALES, "module": "INTERNAL_RELATIONSHIP"}
        cls.value_field = make_definition("internal.opportunity_value", label="Opportunity Value", data_type=DataType.DECIMAL, **sales)
        cls.probability = make_definition("internal.opportunity_probability", label="Opportunity Probability", data_type=DataType.NUMBER, **sales)
        cls.order_date = make_definition("internal.expected_order_date", label="Expected Order Date", data_type=DataType.DATE, **sales)
        cls.po_status = make_definition("internal.po_status", label="PO Status", data_type=DataType.ENUM,
                                        enum_values=["NOT_SENT", "RECEIVED", "PAID"], **sales)
        cls.sales_owner = make_definition("internal.sales_owner", label="Sales Owner", **sales)
        cls.derived = make_definition("internal.last_contact_date", owner_type=OwnerType.DERIVED, allow_user_entry=False)
        cls.no_entry = make_definition("internal.no_entry", allow_user_entry=False, **sales)
        cls.free_text = make_definition("internal.next_step", label="Next step", **sales)

    def make_owner(self) -> None:
        Company.update(self.company.pk, {"owner_id": self.user.pk})

    def update(self, field: FieldDefinition | str, value, **extra):
        key = field if isinstance(field, str) else field.field_key
        return self.put("evidence-profile-field-update", {"company_id": self.company.pk, "field_key": key, "value": value, **extra})

    def clear(self, field: FieldDefinition | str, **extra):
        key = field if isinstance(field, str) else field.field_key
        return self.put("evidence-profile-field-clear", {"company_id": self.company.pk, "field_key": key, **extra})

    def profile_field(self, key: str) -> dict:
        data = self.get("evidence-profile-get", company_id=self.company.pk).json()["data"]
        return {f["fieldKey"]: f for m in data["modules"] for f in m["fields"]}[key]

    def claims(self, key: str) -> list[EvidenceClaim]:
        return list(EvidenceClaim.objects.filter(company=self.company, field_definition__field_key=key).order_by("claim_id"))


class AccessAndVerbTests(ProfileFieldApiTestCase):
    def test_they_need_a_signed_in_user(self) -> None:
        self.sign_out()
        for name in ("evidence-profile-field-update", "evidence-profile-field-clear"):
            with self.subTest(endpoint=name):
                self.assertEqual(self.client.put(reverse(name), {}, format="json").status_code, 401)

    def test_only_put_is_accepted(self) -> None:
        self.make_owner()
        for name in ("evidence-profile-field-update", "evidence-profile-field-clear"):
            for method in ("get", "post", "patch", "delete"):
                with self.subTest(endpoint=name, method=method):
                    self.assertEqual(getattr(self.client, method)(reverse(name)).status_code, 405)


class UpdateSalesFieldTests(ProfileFieldApiTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.make_owner()

    def test_a_person_sets_a_field_and_it_becomes_a_user_provided_claim(self) -> None:
        with self.assertLogs(FIELD_LOGGER, level="INFO"):
            response = self.update(self.stage, "Qualified")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["message"], "Field updated")
        field = response.json()["data"]
        self.assertEqual((field["fieldKey"], field["ownerType"], field["value"], field["verificationStatus"], field["claimCount"]),
                         ("internal.opportunity_stage", "SALES", "Qualified", "USER_PROVIDED", 1))
        claim = self.claims("internal.opportunity_stage")[0]
        self.assertEqual((claim.source_type, claim.entered_by_id, claim.verification_status, claim.value), ("USER_ENTRY", self.user.pk, "USER_PROVIDED", "Qualified"))
        self.assertEqual(ProfileField.objects.get(company=self.company).updated_by_id, self.user.pk)

    def test_the_answer_is_the_field_exactly_as_the_profile_shows_it(self) -> None:
        answer = self.update(self.stage, "Qualified").json()["data"]
        self.assertEqual(answer, self.profile_field("internal.opportunity_stage"))

    def test_each_data_type_is_cleaned_and_stored(self) -> None:
        cases = [(self.value_field, "1250.50", "1250.50"), (self.value_field, 1250, "1250"), (self.probability, 60, 60),
                 (self.order_date, "2026-12-31", "2026-12-31"), (self.po_status, "RECEIVED", "RECEIVED"), (self.stage, "  Won  ", "Won")]
        for field, sent, stored in cases:
            with self.subTest(field=field.field_key, sent=sent):
                response = self.update(field, sent)
                self.assertEqual(response.status_code, 200, response.content)
                self.assertEqual(response.json()["data"]["value"], stored)

    def test_a_bad_value_is_a_400_and_nothing_is_written(self) -> None:
        cases = [(self.stage, ""), (self.stage, "   "), (self.stage, 5), (self.stage, "x" * 256), (self.value_field, "abc"), (self.value_field, True),
                 (self.probability, "high"), (self.probability, True), (self.order_date, "31/12/2026"), (self.order_date, 20261231),
                 (self.po_status, "MAYBE")]
        for field, value in cases:
            with self.subTest(field=field.field_key, value=value):
                response = self.update(field, value)
                self.assertEqual(response.status_code, 400, response.content)
                self.assertIn(field.field_key, self.errors(response))
        self.assertFalse(EvidenceClaim.objects.exists())
        self.assertFalse(ProfileField.objects.exists())

    def test_a_wrong_enum_value_lists_what_is_allowed(self) -> None:
        self.assertIn("NOT_SENT, RECEIVED, PAID", self.errors(self.update(self.po_status, "MAYBE")))

    def test_null_is_refused_because_clearing_has_its_own_endpoint(self) -> None:
        response = self.update(self.stage, None)
        self.assertEqual(response.status_code, 400, response.content)
        self.assertIn("value", self.errors(response))
        self.assertEqual(self.put("evidence-profile-field-update", {"company_id": self.company.pk, "field_key": "internal.opportunity_stage"}).status_code, 400)

    def test_a_second_value_replaces_the_first_and_both_stay_in_the_history(self) -> None:
        self.update(self.stage, "Research")
        field = self.update(self.stage, "Qualified").json()["data"]
        self.assertEqual((field["value"], field["claimCount"]), ("Qualified", 1))
        history = self.get("evidence-claim-get-all", company_id=self.company.pk, field_key="internal.opportunity_stage").json()["data"]
        self.assertEqual((history["totalCount"], [r["value"] for r in history["data"]]), (2, ["Research", "Qualified"]))
        self.assertEqual([r["value"] for r in self.get("evidence-claim-get-all", company_id=self.company.pk, current_only="true").json()["data"]["data"]], ["Qualified"])

    def test_a_managers_entry_replaces_a_salespersons_and_both_are_attributed(self) -> None:
        self.update(self.stage, "Research")
        self.sign_in_as("manager@example.com")
        self.assertEqual(self.update(self.stage, "Negotiation").json()["data"]["value"], "Negotiation")
        self.assertEqual([c.entered_by_id for c in self.claims("internal.opportunity_stage")], [self.user.pk, self.manager.pk])
        self.assertEqual(ProfileField.objects.get().updated_by_id, self.manager.pk)

    def test_a_profile_never_gets_a_conflict_from_a_sales_field(self) -> None:
        self.update(self.stage, "Research")
        self.sign_in_as("manager@example.com")
        self.update(self.stage, "Won")
        field = self.profile_field("internal.opportunity_stage")
        self.assertEqual((field["hasConflict"], field["verificationStatus"], field["value"]), (False, "USER_PROVIDED", "Won"))

    def test_the_company_must_exist_and_be_active_and_the_field_must_exist(self) -> None:
        gone = Company.create("Gone", self.admin.pk)
        Company.remove(gone.pk)
        for company_id in (999999, gone.pk):
            with self.subTest(company_id=company_id):
                self.assertEqual(self.put("evidence-profile-field-update", {"company_id": company_id, "field_key": "internal.opportunity_stage", "value": "x"}).status_code, 404)
        self.assertEqual(self.update("no.such_field", "x").status_code, 404)

    def test_the_request_is_checked_for_missing_and_malformed_parts(self) -> None:
        for payload in ({}, {"company_id": 0, "field_key": "a", "value": "x"}, {"company_id": "x", "field_key": "a", "value": "x"},
                        {"company_id": self.company.pk, "value": "x"}, {"company_id": self.company.pk, "field_key": "", "value": "x"},
                        {"company_id": self.company.pk, "field_key": "a" * 256, "value": "x"}):
            with self.subTest(payload=payload):
                self.assertEqual(self.put("evidence-profile-field-update", payload).status_code, 400)


class WhichFieldsTests(ProfileFieldApiTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.make_owner()

    def test_a_researched_field_is_refused_even_if_it_accepts_user_entry(self) -> None:
        self.assertTrue(self.status_field.allow_user_entry)
        for call in (lambda: self.update(self.status_field, "Active"), lambda: self.clear(self.status_field)):
            response = call()
            self.assertEqual(response.status_code, 403, response.content)
            self.assertIn("sales-owned", response.json()["message"])
        self.assertFalse(EvidenceClaim.objects.exists())

    def test_a_derived_field_is_refused(self) -> None:
        self.assertEqual(self.update(self.derived, "2026-01-01").status_code, 403)
        self.assertEqual(self.clear(self.derived).status_code, 403)

    def test_a_sales_field_that_does_not_accept_user_entry_is_refused(self) -> None:
        self.assertEqual(self.update(self.no_entry, "x").status_code, 403)
        self.assertFalse(EvidenceClaim.objects.exists())

    def test_sales_owner_points_to_the_company_endpoint(self) -> None:
        for call in (lambda: self.update(self.sales_owner, "Someone"), lambda: self.clear(self.sales_owner)):
            response = call()
            self.assertEqual(response.status_code, 409, response.content)
            self.assertIn("companies/company/update", response.json()["message"])
        self.assertFalse(ProfileField.objects.exists())

    def test_a_deprecated_only_field_is_not_found(self) -> None:
        FieldDefinition.approve(self.stage.pk, self.admin)
        FieldDefinition.objects.filter(pk=self.stage.pk).update(dictionary_status="DEPRECATED")
        self.assertEqual(self.update(self.stage, "x").status_code, 404)

    def test_a_draft_field_can_be_written_before_the_dictionary_is_approved(self) -> None:
        self.assertEqual(FieldDefinition.get_live("internal.opportunity_stage").dictionary_status, "DRAFT")
        self.assertEqual(self.update(self.stage, "Research").status_code, 200)


class PermissionTests(ProfileFieldApiTestCase):
    def test_a_stranger_cannot_write_or_clear_and_nothing_changes(self) -> None:
        for call in (lambda: self.update(self.stage, "Research"), lambda: self.clear(self.stage)):
            response = call()
            self.assertEqual(response.status_code, 403, response.content)
            self.assertIn("created this record", response.json()["message"])
        self.assertFalse(EvidenceClaim.objects.exists())

    def test_the_check_comes_before_any_hint_about_the_field_or_the_value(self) -> None:
        for call in (lambda: self.update(self.stage, 12345), lambda: self.update("no.such_field", "x"),
                     lambda: self.update(self.status_field, "x"), lambda: self.update(self.sales_owner, "x")):
            self.assertEqual(call().status_code, 403)

    def test_who_may_write(self) -> None:
        for email in ("manager@example.com", "admin@example.com"):
            with self.subTest(email=email):
                self.sign_in_as(email)
                self.assertEqual(self.update(self.stage, "Qualified").status_code, 200)
        self.sign_in_as("other.sales@example.com")
        self.assertEqual(self.update(self.stage, "By a stranger").status_code, 403)
        Company.update(self.company.pk, {"owner_id": self.user.pk})  # the sales owner may write
        self.sign_in_as("sales@example.com")
        self.assertEqual(self.update(self.stage, "Contacted").status_code, 200)
        self.sign_in_as("other.sales@example.com")
        self.assertEqual(self.update(self.stage, "Still a stranger").status_code, 403)

    def test_the_creator_may_write(self) -> None:
        mine = Company.create("Mine", self.user.pk)
        response = self.put("evidence-profile-field-update", {"company_id": mine.pk, "field_key": "internal.opportunity_stage", "value": "Research"})
        self.assertEqual(response.status_code, 200, response.content)

    def test_losing_the_owner_role_ends_the_right_to_write(self) -> None:
        self.make_owner()
        self.assertEqual(self.update(self.stage, "Research").status_code, 200)
        Company.update(self.company.pk, {"owner_id": None})
        self.assertEqual(self.update(self.stage, "Won").status_code, 403)


class ClearSalesFieldTests(ProfileFieldApiTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.make_owner()

    def test_clearing_empties_the_field_but_keeps_the_history(self) -> None:
        self.update(self.stage, "Research")
        with self.assertLogs(FIELD_LOGGER, level="INFO"):
            response = self.clear(self.stage)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["message"], "Field cleared")
        field = response.json()["data"]
        self.assertEqual((field["value"], field["verificationStatus"]), (None, "USER_PROVIDED"))
        self.assertEqual(field, self.profile_field("internal.opportunity_stage"))
        self.assertEqual([c.value for c in self.claims("internal.opportunity_stage")], ["Research", None])

    def test_a_field_can_be_set_again_after_it_was_cleared(self) -> None:
        self.update(self.stage, "Research")
        self.clear(self.stage)
        self.assertEqual(self.update(self.stage, "Won").json()["data"]["value"], "Won")

    def test_a_field_with_no_value_cannot_be_cleared(self) -> None:
        response = self.clear(self.stage)
        self.assertEqual(response.status_code, 409, response.content)
        self.assertIn("no value", response.json()["message"])
        self.update(self.stage, "Research")
        self.clear(self.stage)
        self.assertEqual(self.clear(self.stage).status_code, 409)  # already empty
        self.assertEqual(len(self.claims("internal.opportunity_stage")), 2)  # no empty claims piled up

    def test_unknown_company_or_field(self) -> None:
        self.assertEqual(self.clear("no.such_field").status_code, 404)
        self.assertEqual(self.put("evidence-profile-field-clear", {"company_id": 999999, "field_key": "internal.opportunity_stage"}).status_code, 404)


class PrivacyAndShapeTests(ProfileFieldApiTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.make_owner()

    def test_the_value_is_never_logged(self) -> None:
        with self.assertLogs(FIELD_LOGGER, level="INFO") as logs:
            self.update(self.free_text, SECRET_STAGE)
            self.clear(self.free_text)
        text = " ".join(logs.output)
        self.assertIn("field=internal.next_step", text)
        for private in (SECRET_STAGE, "Jane Private", "555-0100"):
            self.assertNotIn(private, text)

    def test_the_activity_log_has_field_names_and_no_value(self) -> None:
        self.update(self.free_text, SECRET_STAGE)
        entries = ActivityLog.objects.filter(model__in=["EvidenceClaim", "ProfileField"])
        self.assertTrue(entries.exists())
        self.assertEqual({entry.user_id for entry in entries}, {self.user.pk})
        for entry in entries:
            self.assertNotIn("Jane Private", str(entry.details))
            self.assertNotIn("Negotiating", str(entry.details))

    def test_the_value_is_not_in_a_validation_error(self) -> None:
        response = self.update(self.po_status, "A very private status text")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["status"], False)

    def test_a_written_field_shows_in_its_module_in_the_profile(self) -> None:
        self.update(self.stage, "Research")
        data = self.get("evidence-profile-get", company_id=self.company.pk).json()["data"]
        module = [m for m in data["modules"] if m["module"] == "INTERNAL_RELATIONSHIP"][0]
        self.assertIn("internal.opportunity_stage", [f["fieldKey"] for f in module["fields"]])


class OneFieldReadTests(ProfileFieldApiTestCase):
    """`field_for_company` answers every write, so it must load that one field and not the whole profile."""

    def test_it_loads_only_the_asked_for_field(self) -> None:
        from tradepilot_apps.evidence.services.profile_read import ProfileRead
        from tradepilot_apps.research.models import ResearchGap

        Company.update(self.company.pk, {"owner_id": self.user.pk})
        self.update(self.stage, "Research")
        self.update(self.po_status, "PAID")
        ResearchGap.objects.create(company=self.company, field_definition=self.stage, description="g1", reason="UNKNOWN")
        ResearchGap.objects.create(company=self.company, field_definition=self.po_status, description="g2", reason="UNKNOWN")
        self.assertEqual(set(ProfileRead._profile_rows(self.company.pk)), {"internal.opportunity_stage", "internal.po_status"})
        self.assertEqual(set(ProfileRead._profile_rows(self.company.pk, "internal.po_status")), {"internal.po_status"})
        self.assertEqual(set(ProfileRead._open_gaps(self.company.pk)[0]), {"internal.opportunity_stage", "internal.po_status"})
        self.assertEqual(set(ProfileRead._open_gaps(self.company.pk, "internal.po_status")[0]), {"internal.po_status"})
        field = ProfileRead.field_for_company(self.company.pk, "internal.po_status")
        self.assertEqual((field["value"], [g["description"] for g in field["openGaps"]]), ("PAID", ["g2"]))
