from pathlib import Path

from django.test import SimpleTestCase

from tradepilot_apps.common.api_contract import BEGIN, END, api_routes, build_schema, render, splice

CONTRACT = Path(__file__).resolve().parents[3] / "docs" / "api-contract.md"
SUCCESS_CODES = {"auth/register/": "202", "auth/password/forgot/": "202", "auth/user/create/": "201", "companies/company/create/": "201",
                 "companies/contact/create/": "201", "notes-actions/note/create/": "201", "notes-actions/action/create/": "201",
                 "research/run/create/": "201", "research/criteria/create/": "201", "scoring/score/create/": "201", "scoring/fit/score/create/": "201", "scoring/score/create_manual/": "201", "tanshu/capability/create/": "201",
                 "intake/import/create/": "201", "evidence/claim/create/": "201", "evidence/claim/verify/": "201"}
# Routes that carry a throttle class can answer 429; the set is read from the views, so a new throttle shows up here.
THROTTLED = {path for path, (view, _) in api_routes().items() if view.throttle_classes}


class ApiContractTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.schema = build_schema()

    def operations(self):
        for path, methods in self.schema["paths"].items():
            for method, operation in methods.items():
                yield path.split("/api/v1/", 1)[1], method, operation

    def test_the_committed_contract_is_the_current_one(self) -> None:
        text = CONTRACT.read_text()
        self.assertIn(BEGIN, text)
        self.assertIn(END, text)
        self.assertEqual(splice(text, render(self.schema)), text, "run `python manage.py export_api_contract` and commit the result")

    def test_every_route_is_in_the_contract(self) -> None:
        text = CONTRACT.read_text()
        for path in api_routes():
            with self.subTest(route=path):
                self.assertIn(f"/api/v1/{path}`", text)

    def test_every_operation_has_a_short_summary_and_a_description(self) -> None:
        summaries = []
        for path, _, operation in self.operations():
            with self.subTest(route=path):
                self.assertTrue(operation.get("summary"), "missing summary")
                self.assertLessEqual(len(operation["summary"]), 60)
                self.assertTrue(operation.get("description"), "missing description")
                summaries.append(operation["summary"])
        self.assertEqual(len(summaries), len(set(summaries)), "two operations share a summary")

    def test_throttled_routes_list_429_and_nothing_else_does(self) -> None:
        self.assertEqual(THROTTLED, {"auth/login/", "auth/register/", "auth/user/update_password/", "auth/password/forgot/", "auth/password/reset/"})
        for path, _, operation in self.operations():
            with self.subTest(route=path):
                self.assertEqual("429" in operation["responses"], path in THROTTLED)

    def test_a_create_documents_the_status_it_really_returns(self) -> None:
        for path, _, operation in self.operations():
            with self.subTest(route=path):
                success = [code for code in operation["responses"] if code.startswith("2")]
                self.assertEqual(success, [SUCCESS_CODES.get(path, "200")])

    def test_every_protected_route_documents_401_and_the_public_ones_do_not_need_a_token(self) -> None:
        public = {"auth/login/", "auth/refresh/", "auth/register/", "auth/password/forgot/", "auth/password/reset/"}
        for path, _, operation in self.operations():
            with self.subTest(route=path):
                self.assertIn("401", operation["responses"])
                self.assertEqual("security" not in operation or operation.get("security") == [{}], path in public)
