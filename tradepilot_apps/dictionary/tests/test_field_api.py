from pathlib import Path

from django.core.management import call_command
from django.urls import reverse

from tradepilot_apps.dictionary.models import DictionaryStatus, FieldDefinition
from tradepilot_apps.evidence.tests.api_base import EvidenceApiTestCase
from tradepilot_apps.evidence.tests.factories import make_definition

DRAFT_CSV = Path(__file__).resolve().parent.parent / "data" / "field_dictionary_draft.csv"


class FieldApiTestCase(EvidenceApiTestCase):
    def approve(self, definition: FieldDefinition) -> FieldDefinition:
        return FieldDefinition.approve(definition.pk, self.admin)

    def keys(self, response) -> list[str]:
        return [row["fieldKey"] for row in response.json()["data"]["data"]]


class FieldAuthenticationAndWriteTests(FieldApiTestCase):
    def test_every_endpoint_needs_a_signed_in_user(self) -> None:
        self.sign_out()
        for name in ("dictionary-field-get", "dictionary-field-get-all"):
            with self.subTest(endpoint=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 401)

    def test_the_dictionary_cannot_be_changed_over_http(self) -> None:
        for name in ("dictionary-field-get", "dictionary-field-get-all"):
            for method in ("post", "put", "patch", "delete"):
                with self.subTest(endpoint=name, method=method):
                    response = getattr(self.client, method)(reverse(name), {"field_key": "x"}, format="json")
                    self.assertEqual(response.status_code, 405, response.content)
        self.assertEqual(FieldDefinition.objects.filter(dictionary_status="APPROVED").count(), 0)


class GetFieldApiTests(FieldApiTestCase):
    def test_a_field_by_id_in_camel_case(self) -> None:
        response = self.get("dictionary-field-get", field_definition_id=self.model_field.pk)
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()["data"]
        self.assertEqual((data["fieldKey"], data["label"], data["module"], data["ownerType"]),
                         ("company.business_model", "Business model", "COMPANY_PROFILE", "RESEARCH"))
        self.assertEqual((data["minSourceCategories"], data["dictionaryStatus"], data["version"]), (3, "DRAFT", 1))
        self.assertEqual(response.json()["message"], "Field fetched")

    def test_a_field_by_key_is_the_live_version(self) -> None:
        approved = self.approve(self.status_field)
        FieldDefinition.new_draft_version("company.status", {"label": "Status v2"})
        data = self.get("dictionary-field-get", field_key="company.status").json()["data"]
        self.assertEqual((data["fieldDefinitionId"], data["dictionaryStatus"], data["label"]), (approved.pk, "APPROVED", "Status"))

    def test_a_key_with_only_a_draft_returns_the_draft(self) -> None:
        self.assertEqual(self.get("dictionary-field-get", field_key="company.status").json()["data"]["dictionaryStatus"], "DRAFT")

    def test_send_exactly_one_identifier(self) -> None:
        for params in ({}, {"field_key": "company.status", "field_definition_id": self.status_field.pk}, {"field_key": "  "}):
            with self.subTest(params=params):
                response = self.get("dictionary-field-get", **params)
                self.assertEqual(response.status_code, 400, response.content)

    def test_unknown_fields_are_a_404(self) -> None:
        for params in ({"field_definition_id": 999999}, {"field_key": "no.such_field"}):
            with self.subTest(params=params):
                self.assertEqual(self.get("dictionary-field-get", **params).status_code, 404)

    def test_values_selects_fields_and_refuses_unknown_names(self) -> None:
        response = self.get("dictionary-field-get", field_key="company.status", values="fieldKey,label")
        self.assertEqual(response.json()["data"], {"fieldKey": "company.status", "label": "Status"})
        for values in ("password", "field_key", "created_by"):
            with self.subTest(values=values):
                self.assertEqual(self.get("dictionary-field-get", field_key="company.status", values=values).status_code, 400)


class ListFieldsApiTests(FieldApiTestCase):
    def test_fields_come_back_in_dictionary_order_with_paging(self) -> None:
        response = self.get("dictionary-field-get-all", limit=2)
        data = response.json()["data"]
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual((len(data["data"]), data["presentPage"], data["totalPage"], data["totalCount"]), (2, 1, 2, 4))
        self.assertIn("page_num=2", data["nextPageUrl"])

    def test_deprecated_versions_are_left_out_unless_asked_for(self) -> None:
        old = self.approve(self.status_field)
        newer = FieldDefinition.new_draft_version("company.status", {"label": "Status v2"})
        self.approve(newer)
        everything = self.get("dictionary-field-get-all").json()["data"]["data"]
        self.assertNotIn(old.pk, [row["fieldDefinitionId"] for row in everything])
        deprecated = self.get("dictionary-field-get-all", dictionary_status="DEPRECATED").json()["data"]["data"]
        self.assertEqual([row["fieldDefinitionId"] for row in deprecated], [old.pk])

    def test_named_filters_combine_and_blank_ones_are_ignored(self) -> None:
        self.approve(self.status_field)
        cases = [({"module": "INTERNAL_RELATIONSHIP"}, ["internal.opportunity_stage"]),
                 ({"owner_type": "SALES"}, ["internal.opportunity_stage"]),
                 ({"dictionary_status": "APPROVED"}, ["company.status"]),
                 ({"module": "COMPANY_PROFILE", "dictionary_status": "DRAFT"}, ["company.business_model"]),
                 ({"module": "", "owner_type": "", "dictionary_status": ""}, 4)]
        for params, expected in cases:
            with self.subTest(params=params):
                keys = self.keys(self.get("dictionary-field-get-all", **params))
                self.assertEqual(len(keys) if isinstance(expected, int) else sorted(keys), expected)

    def test_a_wrong_choice_lists_what_is_allowed(self) -> None:
        for params in ({"module": "NOPE"}, {"owner_type": "ROBOT"}, {"dictionary_status": "LIVE"}):
            with self.subTest(params=params):
                response = self.get("dictionary-field-get-all", **params)
                self.assertEqual(response.status_code, 400, response.content)
                self.assertIn("Allowed values", self.errors(response))

    def test_search_looks_at_the_key_and_the_label(self) -> None:
        self.assertEqual(self.keys(self.get("dictionary-field-get-all", search_key="marketplaces")), ["channels.marketplaces"])
        self.assertEqual(self.keys(self.get("dictionary-field-get-all", search_key="OPPORTUNITY STAGE")), ["internal.opportunity_stage"])

    def test_sort_and_filter_use_response_field_names(self) -> None:
        make_definition("a.first", sort_order=-5)
        self.assertEqual(self.keys(self.get("dictionary-field-get-all"))[0], "a.first")
        self.assertEqual(self.keys(self.get("dictionary-field-get-all", sort_by="fieldKey", sort_order="desc"))[0], "internal.opportunity_stage")
        self.assertEqual(self.keys(self.get("dictionary-field-get-all", filter_key="ownerType", filter_value="SALES")), ["internal.opportunity_stage"])
        for params in ({"filter_key": "approvedById", "filter_value": "1"}, {"sort_by": "nope"}, {"sort_by": "password"},
                       {"filter_key": "password", "filter_value": "x"}):
            with self.subTest(params=params):
                self.assertEqual(self.get("dictionary-field-get-all", **params).status_code, 400)

    def test_the_real_draft_dictionary_is_served_in_full(self) -> None:
        FieldDefinition.objects.all().delete()
        call_command("load_field_dictionary", str(DRAFT_CSV), verbosity=0)
        first = self.get("dictionary-field-get-all", limit=100).json()["data"]
        second = self.get("dictionary-field-get-all", limit=100, page_num=2).json()["data"]
        self.assertEqual((first["totalCount"], first["totalPage"], len(first["data"]), len(second["data"])), (173, 2, 100, 73))
        self.assertEqual({row["dictionaryStatus"] for row in first["data"] + second["data"]}, {DictionaryStatus.DRAFT})
        sales = self.get("dictionary-field-get-all", owner_type="SALES", limit=100).json()["data"]
        self.assertEqual(sales["totalCount"], 32)
        self.assertIn("internal.sales_owner", [row["fieldKey"] for row in sales["data"]])
