import logging
from types import SimpleNamespace

from django.test import SimpleTestCase, TestCase
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.test import APIClient

from tradepilot_apps.accounts.models import User, UserRole
from tradepilot_apps.accounts.permissions import IsAdminRole, IsManagerOrAdminRole
from tradepilot_apps.common.api_contract import api_routes
from tradepilot_apps.common.request_context import NO_REQUEST_ID, RequestIdFilter, request_id_var
from tradepilot_apps.companies.models import Company

PASSWORD = "correct-horse-battery-9"
PREFIX = "api/v1/"

# The whole access model in one place. A new endpoint that is not listed here fails these tests until someone decides.
PUBLIC = {"auth/login/", "auth/refresh/", "auth/register/", "auth/password/forgot/", "auth/password/reset/"}
ADMIN_ONLY = {"auth/user/create/", "auth/user/reset_password/", "scoring/config/activate/", "scoring/fit/config/activate/"}
MANAGER_OR_ADMIN = {"tanshu/capability/create/", "tanshu/capability/update/", "tanshu/capability/delete/", "tanshu/profile/update/",
                    "companies/company/delete/", "companies/company/restore/", "evidence/conflict/resolve/", "evidence/conflict/reopen/",
                    "evidence/claim/verify/", "companies/contact/verify/",
                    "companies/company/merge/", "companies/company/merge_preview/"}


ROUTES = api_routes()


class RouteGuardTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin = User.objects.create_user("admin@example.com", PASSWORD, name="Admin", role=UserRole.ADMIN)
        cls.sales = User.objects.create_user("sales@example.com", PASSWORD, name="Sales")
        cls.gone = User.objects.create_user("gone@example.com", PASSWORD, name="Gone")

    def token(self, email: str) -> str:
        response = APIClient().post("/api/v1/auth/login/", {"email": email, "password": PASSWORD}, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["data"]["accessToken"]

    def client_for(self, email: str) -> APIClient:
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.token(email)}")
        return client

    def test_the_routes_are_found(self) -> None:
        self.assertGreaterEqual(len(ROUTES), 45)
        self.assertTrue(PUBLIC | ADMIN_ONLY | MANAGER_OR_ADMIN <= set(ROUTES))
        for path, (_, verbs) in ROUTES.items():
            self.assertEqual(len(verbs), 1, f"{path} must answer exactly one verb")

    def test_every_route_states_its_permission_and_only_the_listed_ones_are_public(self) -> None:
        for path, (view, _) in ROUTES.items():
            with self.subTest(route=path):
                permissions = list(view.permission_classes)
                if path in PUBLIC:
                    self.assertEqual(permissions, [AllowAny])
                elif path in ADMIN_ONLY:
                    self.assertEqual(permissions, [IsAdminRole])
                elif path in MANAGER_OR_ADMIN:
                    self.assertEqual(permissions, [IsManagerOrAdminRole])
                else:
                    self.assertEqual(permissions, [IsAuthenticated])

    def test_nothing_but_the_public_routes_answers_a_stranger(self) -> None:
        stranger = APIClient()
        for path, (_, verbs) in ROUTES.items():
            if path in PUBLIC:
                continue
            with self.subTest(route=path):
                response = getattr(stranger, verbs[0])(f"/{PREFIX}{path}", {}, format="json")
                self.assertEqual(response.status_code, 401, response.content)
                self.assertEqual(response.json()["status"], False)
                self.assertIn("Bearer", response["WWW-Authenticate"])

    def test_a_deactivated_person_with_a_token_that_is_still_valid_is_turned_away_everywhere(self) -> None:
        client = self.client_for("gone@example.com")
        User.objects.filter(pk=self.gone.pk).update(is_active=False)
        for path, (_, verbs) in ROUTES.items():
            if path in PUBLIC:
                continue
            with self.subTest(route=path):
                self.assertEqual(getattr(client, verbs[0])(f"/{PREFIX}{path}", {}, format="json").status_code, 401)

    def test_a_sales_user_is_refused_on_exactly_the_role_restricted_routes(self) -> None:
        client = self.client_for("sales@example.com")
        for path in sorted(ADMIN_ONLY | MANAGER_OR_ADMIN):
            with self.subTest(route=path):
                verb = ROUTES[path][1][0]
                self.assertEqual(getattr(client, verb)(f"/{PREFIX}{path}", {}, format="json").status_code, 403)

    def test_a_refusal_is_logged_with_the_person_it_refused_and_nothing_else_about_them(self) -> None:
        client = self.client_for("sales@example.com")
        with self.assertLogs("tradepilot_apps.common.exceptions.responses", level="WARNING") as logged:
            client.delete("/api/v1/companies/company/delete/", {"company_id": 1}, format="json")
        text = "\n".join(logged.output)
        self.assertIn(f"user_id={self.sales.pk}", text)
        self.assertNotIn("sales@example.com", text)
        self.assertNotIn("Sales", text.replace("SALES", ""))

    def test_a_route_answers_only_its_own_verb(self) -> None:
        client = self.client_for("admin@example.com")
        for path, (_, verbs) in ROUTES.items():
            if path in PUBLIC:
                continue
            for verb in [other for other in ("get", "post", "put", "patch", "delete") if other not in verbs]:
                with self.subTest(route=path, verb=verb):
                    self.assertEqual(getattr(client, verb)(f"/{PREFIX}{path}", {}, format="json").status_code, 405)


class RequestIdOnDjangoLogLinesTests(SimpleTestCase):
    """Django logs a 4xx response after the middleware finished, so the id has to come from the record's request."""

    def record(self, **extra) -> logging.LogRecord:
        record = logging.LogRecord("django.request", logging.WARNING, __file__, 1, "Forbidden: /x", None, None)
        for name, value in extra.items():
            setattr(record, name, value)
        return record

    def test_a_record_that_carries_its_request_uses_that_requests_id(self) -> None:
        record = self.record(request=SimpleNamespace(request_id="abc12345"))
        RequestIdFilter().filter(record)
        self.assertEqual(record.request_id, "abc12345")

    def test_otherwise_the_id_of_the_request_being_served_is_used(self) -> None:
        token = request_id_var.set("served-1234")
        try:
            record = self.record()
            RequestIdFilter().filter(record)
        finally:
            request_id_var.reset(token)
        self.assertEqual(record.request_id, "served-1234")

    def test_outside_a_request_there_is_a_placeholder(self) -> None:
        record = self.record()
        RequestIdFilter().filter(record)
        self.assertEqual(record.request_id, NO_REQUEST_ID)


class ListColumnWhitelistTests(TestCase):
    """Every list endpoint takes `sort_by`, `filter_key` and `values` from the caller. None of them may reach a column
    that is not an API field (a password hash, a join through the user table), whatever the endpoint."""

    LISTS = {
        "companies/company/get_all/": {}, "companies/contact/get_all/": {"company_id": "<company>"}, "dictionary/field/get_all/": {},
        "evidence/claim/get_all/": {}, "evidence/conflict/get_all/": {}, "research/gap/get_all/": {}, "research/run/get_all/": {},
        "notes-actions/note/get_all/": {}, "notes-actions/action/get_all/": {}, "notes-actions/suggestion/get_all/": {},
        "scoring/config/get_all/": {}, "scoring/score/get_all/": {}, "scoring/fit/score/get_all/": {}, "auth/user/get_all/": {}, "tanshu/capability/get_all/": {}, "companies/pipeline/get_all/": {},
        "scoring/queue/get_all/": {},
        "intake/import/get_all/": {}, "intake/import/row/get_all/": {"batch_id": 1},
        "research/source/get_all/": {}, "research/criteria/get_all/": {}, "companies/resolution/get_all/": {}, "companies/alias/get_all/": {"company_id": "<company>"},
        "companies/relationship/get_all/": {"company_id": "<company>"},
    }
    ATTACKS = {
        "sort_by": ["password", "created_by__password", "owner__password", "id; drop table users"],
        "filter_key": ["password", "created_by__password", "owner__email", "pk__in"],
        "values": ["password", "created_by__password", "company_id,password"],
    }

    @classmethod
    def setUpTestData(cls) -> None:
        person = User.objects.create_user("sales@example.com", PASSWORD, name="Sales")
        cls.company = Company.create("Example Co", person.pk)

    def setUp(self) -> None:
        response = APIClient().post("/api/v1/auth/login/", {"email": "sales@example.com", "password": PASSWORD}, format="json")
        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.json()['data']['accessToken']}")

    def test_the_lists_are_the_lists_that_exist(self) -> None:
        self.assertEqual({path for path in ROUTES if path.endswith("get_all/") and "timeline" not in path}, set(self.LISTS))

    def test_a_column_that_is_not_an_api_field_is_refused_with_a_400(self) -> None:
        for path, base in self.LISTS.items():
            for parameter, attacks in self.ATTACKS.items():
                for attack in attacks:
                    with self.subTest(route=path, parameter=parameter, value=attack):
                        base = {key: self.company.pk if value == "<company>" else value for key, value in base.items()}
                        query = {**base, parameter: attack, **({"filter_value": "x"} if parameter == "filter_key" else {})}
                        response = self.client.get(f"/{PREFIX}{path}", query)
                        self.assertEqual(response.status_code, 400, response.content)
                        self.assertIn("Unsupported column name", str(response.json()["error"]))
