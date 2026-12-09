"""The optional `expected_updated_at`: a change made on an out-of-date copy is refused and nothing is saved."""
from tradepilot_apps.companies.tests.api_base import CompaniesApiTestCase
from tradepilot_apps.companies.models import Company, Contact
from tradepilot_apps.notes_actions.models import Action, Note

STALE = "2020-01-01T00:00:00Z"


class VersionCheckTests(CompaniesApiTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.company = self.make_company()
        self.contact = self.make_contact(self.company)
        self.note = Note.create(self.company.pk, "First", self.user.pk)
        self.action = Action.create(self.company.pk, "Call", "CALL", self.user.pk)

    def cases(self):
        """(route, id parameter, row, change, read route, column that changes, new value)"""
        return (
            ("companies-company-update", "company_id", self.company, {"display_name": "New"}, "companies-company-get", "display_name", "New"),
            ("companies-contact-update", "contact_id", self.contact, {"full_name": "New"}, "companies-contact-get", "full_name", "New"),
            ("notes-note-update", "note_id", self.note, {"content": "New"}, "notes-note-get", "content", "New"),
            ("notes-action-update", "action_id", self.action, {"title": "New"}, "notes-action-get", "title", "New"),
            ("notes-action-update-status", "action_id", self.action, {"status": "CANCELLED"}, "notes-action-get", "status", "CANCELLED"),
        )

    def test_a_stale_copy_is_refused_and_nothing_is_saved(self) -> None:
        for route, key, row, change, _, column, _ in self.cases():
            with self.subTest(route=route):
                before = type(row).objects.values(column, "updated_at").get(pk=row.pk)
                response = self.put(route, {key: row.pk, **change, "expected_updated_at": STALE})
                self.assertEqual(response.status_code, 409, response.content)
                self.assertIn("changed since you loaded it", str(response.json()))
                self.assertEqual(type(row).objects.values(column, "updated_at").get(pk=row.pk), before)

    def test_the_updated_at_that_was_read_is_accepted_once(self) -> None:
        for route, key, row, change, read, column, new in self.cases():
            with self.subTest(route=route):
                seen = self.get(read, **{key: row.pk}).json()["data"]["updatedAt"]
                response = self.put(route, {key: row.pk, **change, "expected_updated_at": seen})
                self.assertEqual(response.status_code, 200, response.content)
                self.assertEqual(type(row).objects.values_list(column, flat=True).get(pk=row.pk), new)
                again = self.put(route, {key: row.pk, **change, "expected_updated_at": seen})
                self.assertEqual(again.status_code, 409, again.content)

    def test_without_it_the_change_is_made_as_before(self) -> None:
        for route, key, row, change, _, _, _ in self.cases():
            with self.subTest(route=route):
                self.assertEqual(self.put(route, {key: row.pk, **change}).status_code, 200)

    def test_it_is_not_a_change_by_itself_and_needs_a_zone(self) -> None:
        for route, key, row, change, _, _, _ in self.cases()[:4]:
            with self.subTest(route=route):
                self.assertEqual(self.put(route, {key: row.pk, "expected_updated_at": STALE}).status_code, 400)
                self.assertEqual(self.put(route, {key: row.pk, **change, "expected_updated_at": "2030-01-01T00:00:00"}).status_code, 400)

    def test_someone_not_allowed_is_told_403_not_409(self) -> None:
        self.sign_in_as("other.sales@example.com")
        for route, key, row, change, _, _, _ in self.cases():
            with self.subTest(route=route):
                self.assertEqual(self.put(route, {key: row.pk, **change, "expected_updated_at": STALE}).status_code, 403)
        self.assertEqual((Company.objects.get().display_name, Contact.objects.get().full_name), ("Example Co", "Pat Example"))
