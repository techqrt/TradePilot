from django.urls import reverse

from tradepilot_apps.companies.models import Company
from tradepilot_apps.evidence.tests.api_base import EvidenceApiTestCase
from tradepilot_apps.evidence.tests.factories import make_definition
from tradepilot_apps.research.models import ResearchGap


class GapApiTestCase(EvidenceApiTestCase):
    def gap(self, description: str = "Who owns the company?", definition=None, reason: str = "UNKNOWN", company=None, **fields) -> ResearchGap:
        return ResearchGap.objects.create(company=company or self.company, field_definition=definition, description=description,
                                          reason=reason, **fields)

    def descriptions(self, response) -> list[str]:
        return [row["description"] for row in response.json()["data"]["data"]]


class GapAccessTests(GapApiTestCase):
    def test_it_needs_a_signed_in_user(self) -> None:
        self.sign_out()
        self.assertEqual(self.client.get(reverse("research-gap-get-all")).status_code, 401)

    def test_gaps_cannot_be_written_over_http(self) -> None:
        for method in ("post", "put", "patch", "delete"):
            with self.subTest(method=method):
                self.assertEqual(getattr(self.client, method)(reverse("research-gap-get-all"), {}, format="json").status_code, 405)


class ListGapsApiTests(GapApiTestCase):
    def test_a_gap_says_what_is_unknown_and_why(self) -> None:
        self.gap("Business model is unclear", self.model_field, "AMBIGUOUS", recommended_research="Check the company website")
        response = self.get("research-gap-get-all", company_id=self.company.pk)
        self.assertEqual(response.status_code, 200, response.content)
        row = response.json()["data"]["data"][0]
        self.assertEqual((row["fieldKey"], row["fieldLabel"], row["reason"], row["status"]), ("company.business_model", "Business model", "AMBIGUOUS", "OPEN"))
        self.assertEqual((row["description"], row["recommendedResearch"]), ("Business model is unclear", "Check the company website"))
        self.assertEqual((row["runId"], row["resolvedByClaimId"]), (None, None))
        self.assertEqual(response.json()["message"], "Research gaps fetched")

    def test_a_company_wide_gap_has_no_field(self) -> None:
        self.gap("Identity is unclear", reason="AMBIGUOUS")
        row = self.get("research-gap-get-all").json()["data"]["data"][0]
        self.assertEqual((row["fieldKey"], row["fieldDefinitionId"], row["fieldLabel"]), (None, None, None))

    def test_newest_first_with_paging(self) -> None:
        for number in range(5):
            self.gap(f"Gap {number}", make_definition(f"gap.field_{number}"))
        first = self.get("research-gap-get-all", limit=2)
        data = first.json()["data"]
        self.assertEqual(self.descriptions(first), ["Gap 4", "Gap 3"])
        self.assertEqual((data["presentPage"], data["totalPage"], data["totalCount"]), (1, 3, 5))
        self.assertEqual(self.get("research-gap-get-all", limit=2, page_num=4).status_code, 400)

    def test_named_filters_combine_and_blank_ones_are_ignored(self) -> None:
        self.gap("a", self.status_field, "UNKNOWN")
        self.gap("b", self.model_field, "CONFLICTING")
        self.gap("c", self.model_field, "UNKNOWN", status="RESOLVED")
        cases = [({"status": "OPEN"}, ["b", "a"]), ({"status": "RESOLVED"}, ["c"]), ({"reason": "CONFLICTING"}, ["b"]),
                 ({"field_key": "company.business_model"}, ["c", "b"]), ({"field_key": "company.business_model", "status": "OPEN"}, ["b"]),
                 ({"status": "", "reason": "", "field_key": "", "company_id": ""}, ["c", "b", "a"])]
        for params, expected in cases:
            with self.subTest(params=params):
                self.assertEqual(self.descriptions(self.get("research-gap-get-all", **params)), expected)

    def test_bad_filters_are_refused(self) -> None:
        for params in ({"status": "CLOSED"}, {"reason": "BORED"}, {"company_id": "x"}, {"company_id": 0},
                       {"filter_key": "password", "filter_value": "x"}, {"sort_by": "nope"}):
            with self.subTest(params=params):
                self.assertEqual(self.get("research-gap-get-all", **params).status_code, 400)

    def test_search_sort_and_values(self) -> None:
        self.gap("Find the buyer for outdoor ranges", reason="UNKNOWN")
        self.gap("Check the registry", reason="UNAVAILABLE")
        self.assertEqual(self.descriptions(self.get("research-gap-get-all", search_key="OUTDOOR")), ["Find the buyer for outdoor ranges"])
        self.assertEqual(self.descriptions(self.get("research-gap-get-all", sort_by="createdAt")), ["Find the buyer for outdoor ranges", "Check the registry"])
        self.assertEqual(self.get("research-gap-get-all", values="gapId,reason").json()["data"]["data"][0].keys(), {"gapId": 1, "reason": 1}.keys())

    def test_a_missing_company_is_a_404_and_a_deactivated_companys_gaps_never_appear(self) -> None:
        other = Company.create("Other Co", self.admin.pk)
        self.gap("hidden", company=other)
        self.gap("kept")
        self.assertEqual(self.get("research-gap-get-all", company_id=999999).status_code, 404)
        Company.remove(other.pk)
        self.assertEqual(self.get("research-gap-get-all", company_id=other.pk).status_code, 404)
        self.assertEqual(self.descriptions(self.get("research-gap-get-all")), ["kept"])
