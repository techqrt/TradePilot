from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase

from tradepilot.config import Configurations, Secret

# Obviously synthetic values for tests only.
LONG_KEY = "k" * 40
BASE_ENVIRONMENT = {
    "SECRET_KEY": LONG_KEY,
    "DB_NAME": "example_db",
    "DB_USER": "example_user",
    "DB_PASSWORD": "example-password-value",
    "DB_HOST": "localhost",
    "DB_PORT": "5432",
}


def build(**overrides: str | None) -> Configurations:
    environment = {**BASE_ENVIRONMENT, **overrides}
    return Configurations.from_reader(environment.get)


class ConfigurationsTests(SimpleTestCase):
    def test_defaults_when_only_required_values_are_set(self) -> None:
        values = build()
        self.assertFalse(values.debug)
        self.assertEqual(values.allowed_hosts, ["localhost", "127.0.0.1"])
        self.assertEqual(values.cors_allowed_origins, [])
        self.assertEqual(values.jwt_access_minutes, 30)
        self.assertEqual(values.jwt_refresh_days, 7)
        self.assertEqual(values.identity_confidence_threshold, 95)
        self.assertIsNone(values.max_source_queries_per_run)
        self.assertEqual(values.log_level, "INFO")
        self.assertEqual(values.gleif_base_url, "")

    def test_missing_required_values_are_all_reported_by_name(self) -> None:
        with self.assertRaises(ImproperlyConfigured) as raised:
            Configurations.from_reader({}.get)
        message = str(raised.exception)
        for name in ("SECRET_KEY", "DB_NAME", "DB_USER", "DB_PASSWORD", "DB_HOST", "DB_PORT"):
            self.assertIn(f"{name} is required", message)

    def test_empty_db_password_is_allowed_but_empty_secret_key_is_not(self) -> None:
        self.assertEqual(build(DB_PASSWORD="").db_password.reveal(), "")
        with self.assertRaises(ImproperlyConfigured):
            build(SECRET_KEY="")

    def test_short_secret_key_is_rejected_unless_debug(self) -> None:
        with self.assertRaisesMessage(ImproperlyConfigured, "SECRET_KEY must be at least"):
            build(SECRET_KEY="short")
        self.assertTrue(build(SECRET_KEY="short", DEBUG="true").debug)

    def test_out_of_range_and_malformed_values_are_rejected_without_echoing_them(self) -> None:
        with self.assertRaises(ImproperlyConfigured) as raised:
            build(
                JWT_ACCESS_MINUTES="10080",
                JWT_REFRESH_DAYS="soon-123",
                IDENTITY_CONFIDENCE_THRESHOLD="101",
                DEBUG="maybe",
                LOG_LEVEL="LOUD",
            )
        message = str(raised.exception)
        self.assertIn("JWT_ACCESS_MINUTES must be between 15 and 60", message)
        self.assertIn("JWT_REFRESH_DAYS must be an integer", message)
        self.assertIn("IDENTITY_CONFIDENCE_THRESHOLD must be between 0 and 100", message)
        self.assertIn("DEBUG must be true or false", message)
        self.assertIn("LOG_LEVEL must be one of", message)
        for value in ("10080", "soon-123", "maybe", "LOUD"):
            self.assertNotIn(value, message)

    def test_lists_are_split_and_trimmed(self) -> None:
        values = build(ALLOWED_HOSTS=" a.example.com , b.example.com ,", CORS_ALLOWED_ORIGINS="https://app.example.com")
        self.assertEqual(values.allowed_hosts, ["a.example.com", "b.example.com"])
        self.assertEqual(values.cors_allowed_origins, ["https://app.example.com"])

    def test_optional_query_budget_is_parsed_when_given(self) -> None:
        self.assertEqual(build(MAX_SOURCE_QUERIES_PER_RUN="25").max_source_queries_per_run, 25)

    def test_secrets_never_appear_in_repr_or_str(self) -> None:
        values = build(LLM_API_KEY="llm-example-value", APOLLO_API_KEY="apollo-example-value")
        text = repr(values) + str(values.secret_key) + str(values.db_password)
        for hidden in (LONG_KEY, "example-password-value", "llm-example-value", "apollo-example-value"):
            self.assertNotIn(hidden, text)
        self.assertEqual(values.llm_api_key.reveal(), "llm-example-value")

    def test_secret_truthiness_reflects_whether_a_value_exists(self) -> None:
        self.assertFalse(Secret(""))
        self.assertTrue(Secret("x"))
        self.assertFalse(build().llm_api_key)
