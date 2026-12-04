import json
import logging

from django.urls import reverse

from tradepilot_apps.accounts.models import IssuedRefreshToken, User, UserRole
from tradepilot_apps.accounts.tests.base import PASSWORD
from tradepilot_apps.activity_log.models import ActivityLog
from tradepilot_apps.companies.models import Company
from tradepilot_apps.companies.tests.api_base import CompaniesApiTestCase
from tradepilot_apps.notes_actions.models import Action
from tradepilot_apps.research.models import ResearchRun

NEW = "another-long-passphrase-42"
LIST, UPDATE, RESET = "auth-user-get-all", "auth-user-update", "auth-user-reset-password"


class UserTestCase(CompaniesApiTestCase):
    def as_admin(self) -> None:
        self.sign_in_as("admin@example.com")

    def rows(self, **query) -> list[dict]:
        response = self.get(LIST, **query)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["data"]["data"]

    def sales(self) -> User:
        return User.objects.get(pk=self.user.pk)


class ListUsersTests(UserTestCase):
    def test_anyone_signed_in_gets_active_names_and_roles_only(self) -> None:
        User.objects.create(email="gone@example.com", name="Gone", is_active=False)
        rows = self.rows(limit=100)
        self.assertTrue(all(set(row) == {"userId", "name", "role"} for row in rows), rows)
        self.assertNotIn("Gone", [row["name"] for row in rows])
        self.assertNotIn("@", json.dumps(rows))

    def test_nothing_about_addresses_or_closed_accounts_can_be_probed(self) -> None:
        for query in ({"values": "email"}, {"sort_by": "email"}, {"filter_key": "isActive", "filter_value": "false"}, {"filter_key": "email", "filter_value": "x"}):
            with self.subTest(query=query):
                self.assertEqual(self.get(LIST, **query).status_code, 400)
        self.assertEqual(self.rows(search_key="admin@example"), [])
        self.assertEqual([row["name"] for row in self.rows(search_key="manag")], ["Manager"])

    def test_an_admin_sees_everything_including_pending_accounts(self) -> None:
        User.objects.create(email="pending@example.com", name="Pending", is_active=False)
        self.as_admin()
        [row] = self.rows(filter_key="isActive", filter_value="false")
        self.assertEqual((row["email"], row["isActive"]), ("pending@example.com", False))
        self.assertEqual([r["email"] for r in self.rows(search_key="pending@")], ["pending@example.com"])
        self.assertNotIn("password", json.dumps(self.rows(limit=100)))

    def test_role_filter_order_and_paging(self) -> None:
        User.objects.create_user("zed@example.com", PASSWORD, name="aaron lower")
        names = [row["name"] for row in self.rows(limit=100)]
        self.assertEqual(names, sorted(names, key=str.lower))
        self.assertEqual({row["role"] for row in self.rows(role="MANAGER")}, {"MANAGER"})
        self.assertEqual(len(self.rows(limit=2)), 2)
        self.assertEqual(self.get(LIST, role="BOSS").status_code, 400)

    def test_it_needs_a_signed_in_person(self) -> None:
        self.sign_out()
        self.assertEqual(self.get(LIST).status_code, 401)


class UpdateUserTests(UserTestCase):
    def update(self, target: User, **fields):
        return self.put(UPDATE, {"target_user_id": target.pk, **fields})

    def test_an_admin_activates_a_registration_and_chooses_the_role(self) -> None:
        pending = User.objects.create_user("p@example.com", PASSWORD, name="Pending", is_active=False)
        self.as_admin()
        response = self.update(pending, is_active=True, role="MANAGER", name="Paula")
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()["data"]
        self.assertEqual((data["name"], data["role"], data["isActive"]), ("Paula", "MANAGER", True))
        self.assertEqual(self.login(email="p@example.com", password=PASSWORD).status_code, 200)

    def test_anyone_changes_their_own_name_and_nothing_else(self) -> None:
        self.assertEqual(self.update(self.user, name="New Me").status_code, 200)
        self.assertEqual(self.sales().name, "New Me")
        for target, fields in ((self.user, {"role": "ADMIN"}), (self.user, {"is_active": False}), (self.user, {"name": "x", "role": "ADMIN"}),
                               (self.other_sales, {"name": "Hijack"})):
            with self.subTest(fields=fields):
                self.assertEqual(self.update(target, **fields).status_code, 403)
        self.sign_in_as("manager@example.com")
        self.assertEqual(self.update(self.other_sales, name="By manager").status_code, 403)
        self.assertEqual((self.sales().role, self.sales().is_active), (UserRole.SALES, True))

    def test_nobody_demotes_or_deactivates_themselves(self) -> None:
        self.as_admin()
        for fields in ({"role": "SALES"}, {"is_active": False}):
            self.assertEqual(self.update(self.admin, **fields).status_code, 409)
        self.assertEqual(self.update(self.admin, role="ADMIN", is_active=True, name="Still Admin").status_code, 200)

    def test_deactivating_ends_the_sessions_and_says_what_needs_a_new_owner(self) -> None:
        company = Company.create("Theirs", self.admin.pk, owner_id=self.other_sales.pk)
        Action.create(company.pk, "t", "CALL", self.admin.pk, status="OPEN", assigned_to_id=self.other_sales.pk, due_at="2027-01-01T10:00:00Z")
        Action.create(company.pk, "draft", "CALL", self.admin.pk, assigned_to_id=self.other_sales.pk)
        self.login(email="other.sales@example.com")
        self.as_admin()
        data = self.update(self.other_sales, is_active=False).json()["data"]
        self.assertEqual((data["ownedCompanies"], data["openFollowUps"]), (1, 1))
        self.assertFalse(IssuedRefreshToken.objects.filter(user=self.other_sales, revoked_at__isnull=True).exists())
        with self.assertLogs(level=logging.WARNING):
            self.assertEqual(self.login(email="other.sales@example.com").status_code, 401)

    def test_a_role_change_ends_refresh_tokens_and_a_rename_does_not(self) -> None:
        self.login(email="other.sales@example.com")
        self.as_admin()
        live = lambda: IssuedRefreshToken.objects.filter(user=self.other_sales, revoked_at__isnull=True).count()
        before = live()
        self.update(self.other_sales, name="Renamed")
        self.assertEqual(live(), before)
        self.update(self.other_sales, role="MANAGER")
        self.assertEqual(live(), 0)

    def test_bad_input_and_unknown_accounts(self) -> None:
        self.as_admin()
        for fields in ({}, {"name": ""}, {"name": 5}, {"role": "BOSS"}, {"is_active": "yes"}):
            with self.subTest(fields=fields):
                self.assertEqual(self.update(self.user, **fields).status_code, 400)
        self.assertEqual(self.put(UPDATE, {"target_user_id": 999999, "name": "x"}).status_code, 404)
        self.update(self.user, name="ok", email="new@example.com")  # the sign-in address cannot be changed here
        self.assertEqual(self.sales().email, "sales@example.com")

    def test_the_change_is_recorded_without_the_name(self) -> None:
        self.as_admin()
        before = ActivityLog.objects.count()
        with self.assertLogs(level=logging.DEBUG) as logs:
            self.update(self.user, name="Zzyzx Private")
        self.assertGreater(ActivityLog.objects.count(), before)
        text = " ".join(logs.output) + " ".join(str(e.details) + e.end_point for e in ActivityLog.objects.all())
        self.assertNotIn("Zzyzx", text)


class ResetPasswordTests(UserTestCase):
    def reset(self, target: User, password: str = NEW):
        return self.put(RESET, {"target_user_id": target.pk, "new_password": password})

    def test_an_admin_sets_a_password_and_the_old_sessions_end(self) -> None:
        old = self.login(email="other.sales@example.com").json()["data"]["accessToken"]
        self.as_admin()
        with self.assertLogs(level=logging.DEBUG) as logs:
            response = self.reset(self.other_sales)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertNotIn(NEW, response.content.decode() + " ".join(logs.output))
        self.assertFalse(IssuedRefreshToken.objects.filter(user=self.other_sales, revoked_at__isnull=True).exists())
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {old}")
        with self.assertLogs(level=logging.WARNING):
            self.assertEqual(self.client.get(reverse("auth-me")).status_code, 401)
        self.assertEqual(self.login(email="other.sales@example.com", password=NEW).status_code, 200)

    def test_only_an_admin_never_for_themselves_and_only_a_strong_password(self) -> None:
        self.assertEqual(self.reset(self.other_sales).status_code, 403)
        self.sign_in_as("manager@example.com")
        self.assertEqual(self.reset(self.other_sales).status_code, 403)
        self.as_admin()
        self.assertEqual(self.reset(self.admin).status_code, 409)
        self.assertEqual(self.reset(self.other_sales, "123").status_code, 400)
        self.assertEqual(self.put(RESET, {"target_user_id": 999999, "new_password": NEW}).status_code, 404)
        self.assertTrue(User.objects.get(pk=self.other_sales.pk).check_password(PASSWORD))


class NamesTests(UserTestCase):
    def test_a_contact_names_who_added_it(self) -> None:
        contact = self.make_contact(self.make_company())
        data = self.get("companies-contact-get", contact_id=contact.pk).json()["data"]
        self.assertEqual((data["createdById"], data["createdByName"]), (self.user.pk, self.user.name))
        [row] = self.get("companies-contact-get-all").json()["data"]["data"]
        self.assertEqual(row["createdByName"], self.user.name)
        self.assertEqual(self.get("companies-contact-get-all", sort_by="createdByName").status_code, 400)

    def test_a_run_names_who_asked(self) -> None:
        run = ResearchRun.objects.create(company=self.make_company(), objective="o", max_source_queries=5, requested_by=self.user)
        self.assertEqual(self.get("research-run-get", run_id=run.pk).json()["data"]["requestedByName"], self.user.name)
        [row] = self.get("research-run-get-all").json()["data"]["data"]
        self.assertEqual(row["requestedByName"], self.user.name)
