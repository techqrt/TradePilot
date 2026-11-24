from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase

from tradepilot.config import BASE_DIR, Configurations, Secret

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
        self.assertEqual(values.max_source_queries_per_run, 40)
        self.assertFalse(values.redis_url)
        self.assertFalse(values.research_auto_on_create)  # automatic research on create is off unless someone switches it on
        self.assertEqual((values.max_grounded_calls_per_run, values.website_fetch_timeout_seconds, values.website_fetch_user_agent), (None, 10, "TradePilotResearch/1.0"))
        self.assertEqual((values.gemini_max_calls_per_minute, values.research_step_max_attempts), (30, 3))
        self.assertEqual(values.log_level, "INFO")
        self.assertEqual(values.gleif_base_url, "")

    def test_the_grounded_search_limit_is_off_unless_it_is_set(self) -> None:
        self.assertIsNone(build().max_grounded_calls_per_run)
        self.assertIsNone(build(MAX_GROUNDED_CALLS_PER_RUN="").max_grounded_calls_per_run)
        self.assertEqual(build(MAX_GROUNDED_CALLS_PER_RUN="6").max_grounded_calls_per_run, 6)
        self.assertEqual(build(MAX_GROUNDED_CALLS_PER_RUN="0").max_grounded_calls_per_run, 0)  # 0 switches paid searches off
        for bad in ("-1", "many"):
            with self.assertRaises(ImproperlyConfigured, msg=bad):
                build(MAX_GROUNDED_CALLS_PER_RUN=bad)

    def test_sqlite_is_the_default_and_needs_no_connection_details(self) -> None:
        values = Configurations.from_reader({"SECRET_KEY": LONG_KEY}.get)
        self.assertEqual(values.db_engine, "SQLITE3")
        self.assertTrue(values.db_name.endswith("db.sqlite3"))
        self.assertEqual((values.db_user, values.db_host, values.db_port), ("", "", ""))
        self.assertFalse(values.db_password)

    def test_sqlite_file_name_is_placed_in_the_project_folder(self) -> None:
        values = build(DB_ENGINE="sqlite3", DB_NAME="local.sqlite3")
        self.assertTrue(values.db_name.endswith("/local.sqlite3"))
        self.assertEqual(Path(values.db_name).parent, BASE_DIR)

    def test_postgresql_requires_every_connection_value_by_name(self) -> None:
        with self.assertRaises(ImproperlyConfigured) as raised:
            Configurations.from_reader({"SECRET_KEY": LONG_KEY, "DB_ENGINE": "postgresql"}.get)
        message = str(raised.exception)
        for name in ("DB_NAME", "DB_USER", "DB_PASSWORD", "DB_HOST", "DB_PORT"):
            self.assertIn(f"{name} is required", message)
        self.assertNotIn("SECRET_KEY is required", message)

    def test_postgresql_is_selected_by_the_engine_value_alone(self) -> None:
        values = build(DB_ENGINE="PostgreSQL")
        self.assertEqual(values.db_engine, "POSTGRESQL")
        self.assertEqual((values.db_name, values.db_host, values.db_port), ("example_db", "localhost", "5432"))

    def test_unknown_engine_is_rejected(self) -> None:
        with self.assertRaisesMessage(ImproperlyConfigured, "DB_ENGINE must be one of SQLITE3, POSTGRESQL"):
            build(DB_ENGINE="mysql")

    def test_missing_secret_key_is_reported(self) -> None:
        with self.assertRaisesMessage(ImproperlyConfigured, "SECRET_KEY is required"):
            Configurations.from_reader({}.get)

    def test_empty_db_password_is_allowed_but_empty_secret_key_is_not(self) -> None:
        self.assertEqual(build(DB_ENGINE="postgresql", DB_PASSWORD="").db_password.reveal(), "")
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
        values = build(GEMINI_API_KEY="gemini-example-value", APOLLO_API_KEY="apollo-example-value")
        text = repr(build(DB_ENGINE="postgresql")) + repr(values) + str(values.secret_key) + str(values.db_password)
        for hidden in (LONG_KEY, "example-password-value", "gemini-example-value", "apollo-example-value"):
            self.assertNotIn(hidden, text)
        self.assertEqual(values.gemini_api_key.reveal(), "gemini-example-value")

    def test_secret_truthiness_reflects_whether_a_value_exists(self) -> None:
        self.assertFalse(Secret(""))
        self.assertTrue(Secret("x"))
        self.assertFalse(build().gemini_api_key)
