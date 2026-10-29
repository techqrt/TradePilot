import time
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from tradepilot_apps.accounts.models import IssuedRefreshToken, User, UserRole

# Obviously synthetic credentials for tests only.
PASSWORD = "correct-horse-battery-9"


class UserModelTests(TestCase):
    def test_password_is_hashed_with_argon2_and_never_stored_in_clear(self) -> None:
        user = User.objects.create_user("sales@example.com", PASSWORD, name="Example Sales")
        self.assertTrue(user.password.startswith("argon2$"))
        self.assertNotIn(PASSWORD, user.password)
        self.assertTrue(user.check_password(PASSWORD))
        self.assertFalse(user.check_password("something-else"))

    def test_argon2_is_the_first_hasher(self) -> None:
        self.assertEqual(settings.PASSWORD_HASHERS[0], "django.contrib.auth.hashers.Argon2PasswordHasher")

    def test_email_is_trimmed_and_lowercased(self) -> None:
        user = User.objects.create_user("  Mixed.Case@Example.COM ", PASSWORD, name="Mixed")
        self.assertEqual(user.email, "mixed.case@example.com")
        self.assertEqual(User.objects.get_by_natural_key("MIXED.case@example.com"), user)

    def test_defaults_and_timestamps(self) -> None:
        user = User.objects.create_user("new@example.com", PASSWORD, name="New")
        self.assertEqual(user.role, UserRole.SALES)
        self.assertTrue(user.is_active)
        self.assertIsNotNone(user.created_at)
        self.assertIsNotNone(user.updated_at)
        self.assertIsNone(user.last_login)

    def test_email_is_required(self) -> None:
        with self.assertRaises(ValueError):
            User.objects.create_user("  ", PASSWORD, name="Nobody")

    def test_email_is_unique_regardless_of_case_even_without_save(self) -> None:
        User.objects.create_user("buyer@example.com", PASSWORD, name="One")
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.create_user("BUYER@example.com", PASSWORD, name="Two")
        # bulk_create skips save(), so only the database constraint can stop this one.
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.bulk_create([User(email="Buyer@Example.com", name="Three")])

    def test_only_active_admins_are_staff(self) -> None:
        admin = User.objects.create_superuser("admin@example.com", PASSWORD, name="Admin")
        self.assertEqual(admin.role, UserRole.ADMIN)
        self.assertTrue(admin.is_staff and admin.has_perm("accounts.add_user") and admin.has_module_perms("accounts"))
        manager = User.objects.create_user("manager@example.com", PASSWORD, name="M", role=UserRole.MANAGER)
        sales = User.objects.create_user("sales@example.com", PASSWORD, name="S")
        for user in (manager, sales):
            self.assertFalse(user.is_staff or user.has_perm("accounts.add_user"))
        admin.is_active = False
        self.assertFalse(admin.is_staff)

    def test_record_login_sets_last_login_and_refreshes_updated_at(self) -> None:
        user = User.objects.create_user("login@example.com", PASSWORD, name="Login")
        before = user.updated_at
        time.sleep(0.01)
        user.record_login()
        user.refresh_from_db()
        self.assertIsNotNone(user.last_login)
        self.assertGreater(user.updated_at, before)

    def test_get_active_ignores_inactive_users(self) -> None:
        user = User.objects.create_user("gone@example.com", PASSWORD, name="Gone")
        self.assertEqual(User.get_active(user.user_id), user)
        User.objects.filter(pk=user.pk).update(is_active=False)
        self.assertIsNone(User.get_active(user.user_id))
        self.assertIsNone(User.get(user.user_id, ["email"]))


class PasswordValidatorTests(TestCase):
    def test_the_four_validators_reject_weak_passwords(self) -> None:
        user = User(email="someone@example.com", name="Someone")
        for weak in ("short1", "12345678901", "password123", "someone@example"):
            with self.subTest(password=weak), self.assertRaises(ValidationError):
                validate_password(weak, user)
        validate_password(PASSWORD, user)


class IssuedRefreshTokenTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.user = User.objects.create_user("token@example.com", PASSWORD, name="Token")

    def make(self, jti: str, lifetime: timedelta = timedelta(days=1)) -> IssuedRefreshToken:
        return IssuedRefreshToken.create(self.user, jti, timezone.now() + lifetime)

    def test_new_token_is_usable_until_revoked(self) -> None:
        self.make("a" * 32)
        self.assertTrue(IssuedRefreshToken.is_usable("a" * 32))
        self.assertTrue(IssuedRefreshToken.revoke("a" * 32))
        self.assertFalse(IssuedRefreshToken.is_usable("a" * 32))

    def test_revoke_succeeds_only_once(self) -> None:
        self.make("b" * 32)
        self.assertTrue(IssuedRefreshToken.revoke("b" * 32))
        self.assertFalse(IssuedRefreshToken.revoke("b" * 32))
        self.assertFalse(IssuedRefreshToken.revoke("unknown"))

    def test_revoke_refreshes_updated_at(self) -> None:
        row = self.make("c" * 32)
        before = row.updated_at
        time.sleep(0.01)
        IssuedRefreshToken.revoke("c" * 32)
        row.refresh_from_db()
        self.assertGreater(row.updated_at, before)
        self.assertIsNotNone(row.revoked_at)

    def test_expired_token_is_not_usable(self) -> None:
        self.make("d" * 32, lifetime=timedelta(seconds=-5))
        self.assertFalse(IssuedRefreshToken.is_usable("d" * 32))

    def test_unknown_token_is_not_usable(self) -> None:
        self.assertFalse(IssuedRefreshToken.is_usable("never-issued"))
