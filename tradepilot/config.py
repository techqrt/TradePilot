from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Callable

from decouple import config
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent

LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")
DB_ENGINES = ("SQLITE3", "POSTGRESQL")
MINIMUM_SECRET_KEY_LENGTH = 32

EnvironmentReader = Callable[[str], str | None]


class Secret:
    """Holds a secret value and never prints it, so it cannot leak through logs or reprs."""

    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        self._value = value

    def reveal(self) -> str:
        return self._value

    def __bool__(self) -> bool:
        return bool(self._value)

    def __repr__(self) -> str:
        return "Secret(****)"

    __str__ = __repr__


@dataclass(frozen=True)
class Configurations:
    """Every setting that comes from the environment. Read it through `configurations`."""

    secret_key: Secret
    debug: bool
    allowed_hosts: list[str]
    cors_allowed_origins: list[str]
    csrf_trusted_origins: list[str]
    db_engine: str
    db_name: str
    db_user: str
    db_password: Secret
    db_host: str
    db_port: str
    jwt_access_minutes: int
    jwt_refresh_days: int
    gemini_api_key: Secret
    gemini_model: str
    gemini_timeout_seconds: int
    gemini_price_input_per_million: Decimal | None
    gemini_price_output_per_million: Decimal | None
    gemini_price_per_thousand_searches: Decimal | None
    gemini_free_searches_per_month: int
    apollo_api_key: Secret
    apollo_max_people_per_company: int  # only for what web research did not find; 0 = never (credits and personal data)
    apollo_max_credits_per_day: int
    gleif_base_url: str
    identity_confidence_threshold: int
    max_source_queries_per_run: int
    max_grounded_calls_per_run: int | None  # None = no separate limit: only the total call budget applies (owner, 2026-11-24)
    research_auto_on_create: bool
    research_auto_continue_unconfirmed: bool
    resolve_grounding_links: bool  # read the real address behind Google's citation links (owner decision, 2026-11-24)
    website_fetch_timeout_seconds: int
    website_fetch_max_bytes: int
    website_fetch_user_agent: str
    redis_url: Secret
    gemini_max_calls_per_minute: int
    research_max_runs_per_user_per_day: int
    research_max_runs_per_day: int
    research_step_max_attempts: int
    upload_max_mb: int
    log_level: str
    media_root: str
    email_host: str  # empty = no mail server: nothing is sent (in DEBUG the emails are written to a folder instead)
    email_port: int
    email_host_user: str
    email_host_password: Secret
    email_use_tls: bool
    email_from: str
    password_reset_url: str  # the frontend page that opens a reset link; empty = reset emails are not sent
    password_reset_minutes: int
    num_proxies: int = 0  # reverse proxies in front of the app; the sign-in limits then count the visitor's own address
    pipeline_currency: str = "USD"  # the one currency of every pipeline amount
    pagination_count: int = 10
    pagination_max_limit: int = 100

    @classmethod
    def from_reader(cls, read: EnvironmentReader) -> "Configurations":
        """Build the settings from `read(name)`, which returns None when a variable is unset.

        All problems are collected and raised together. Messages name the variable and the
        rule, never the value.
        """
        loader = _Loader(read)
        debug = loader.boolean("DEBUG", default=False)
        values = cls(
            secret_key=loader.secret_key(debug=debug),
            debug=debug,
            allowed_hosts=loader.text_list("ALLOWED_HOSTS", default=["localhost", "127.0.0.1"]),
            cors_allowed_origins=loader.text_list("CORS_ALLOWED_ORIGINS", default=[]),
            csrf_trusted_origins=loader.text_list("CSRF_TRUSTED_ORIGINS", default=[]),
            **loader.database(),
            jwt_access_minutes=loader.integer("JWT_ACCESS_MINUTES", default=30, minimum=15, maximum=60),
            jwt_refresh_days=loader.integer("JWT_REFRESH_DAYS", default=7, minimum=1, maximum=30),
            gemini_api_key=Secret(loader.optional("GEMINI_API_KEY", default="")),
            gemini_model=loader.optional("GEMINI_MODEL", default=""),
            gemini_timeout_seconds=loader.integer("GEMINI_TIMEOUT_SECONDS", default=60, minimum=5, maximum=300),
            gemini_price_input_per_million=loader.decimal("GEMINI_PRICE_INPUT_PER_MILLION"),
            gemini_price_output_per_million=loader.decimal("GEMINI_PRICE_OUTPUT_PER_MILLION"),
            gemini_price_per_thousand_searches=loader.decimal("GEMINI_PRICE_PER_THOUSAND_SEARCHES"),
            gemini_free_searches_per_month=loader.integer("GEMINI_FREE_SEARCHES_PER_MONTH", default=5000, minimum=0, maximum=100_000_000),
            apollo_api_key=Secret(loader.optional("APOLLO_API_KEY", default="")),
            apollo_max_people_per_company=loader.integer("APOLLO_MAX_PEOPLE_PER_COMPANY", default=5, minimum=0, maximum=25),
            apollo_max_credits_per_day=loader.integer("APOLLO_MAX_CREDITS_PER_DAY", default=20, minimum=0, maximum=100000),
            gleif_base_url=loader.optional("GLEIF_BASE_URL", default=""),
            identity_confidence_threshold=loader.integer(
                "IDENTITY_CONFIDENCE_THRESHOLD", default=95, minimum=0, maximum=100
            ),
            max_source_queries_per_run=loader.integer("MAX_SOURCE_QUERIES_PER_RUN", default=80, minimum=1, maximum=500),
            max_grounded_calls_per_run=loader.optional_integer("MAX_GROUNDED_CALLS_PER_RUN", minimum=0),
            research_auto_on_create=loader.boolean("RESEARCH_AUTO_ON_CREATE", default=False),
            research_auto_continue_unconfirmed=loader.boolean("RESEARCH_AUTO_CONTINUE_UNCONFIRMED", default=False),
            resolve_grounding_links=loader.boolean("RESOLVE_GROUNDING_LINKS", default=True),
            website_fetch_timeout_seconds=loader.integer("WEBSITE_FETCH_TIMEOUT_SECONDS", default=10, minimum=2, maximum=60),
            website_fetch_max_bytes=loader.integer("WEBSITE_FETCH_MAX_BYTES", default=1_000_000, minimum=10_000, maximum=10_000_000),
            website_fetch_user_agent=loader.optional("WEBSITE_FETCH_USER_AGENT", default="TradePilotResearch/1.0"),
            redis_url=Secret(loader.optional("REDIS_URL", default="")),
            gemini_max_calls_per_minute=loader.integer("GEMINI_MAX_CALLS_PER_MINUTE", default=30, minimum=1, maximum=100000),
            research_max_runs_per_user_per_day=loader.integer("RESEARCH_MAX_RUNS_PER_USER_PER_DAY", default=50, minimum=1, maximum=100000),
            research_max_runs_per_day=loader.integer("RESEARCH_MAX_RUNS_PER_DAY", default=500, minimum=1, maximum=1000000),
            research_step_max_attempts=loader.integer("RESEARCH_STEP_MAX_ATTEMPTS", default=3, minimum=1, maximum=10),
            num_proxies=loader.integer("NUM_PROXIES", default=0, minimum=0, maximum=5),
            pipeline_currency=loader.currency("PIPELINE_CURRENCY", default="USD"),
            upload_max_mb=loader.integer("UPLOAD_MAX_MB", default=10, minimum=1, maximum=100),
            log_level=loader.choice("LOG_LEVEL", default="INFO", choices=LOG_LEVELS),
            media_root=loader.optional("MEDIA_ROOT", default=str(BASE_DIR / "media")),
            **loader.email(debug=debug),
        )
        loader.require_prices_together(values)
        loader.raise_if_invalid()
        return values


class _Loader:
    def __init__(self, read: EnvironmentReader) -> None:
        self._read = read
        self._problems: list[str] = []

    def raise_if_invalid(self) -> None:
        if self._problems:
            raise ImproperlyConfigured(
                "Invalid environment configuration (see .env.example): " + "; ".join(self._problems)
            )

    def _value(self, name: str) -> str | None:
        raw = self._read(name)
        return raw.strip() if raw is not None else None

    def required(self, name: str, allow_empty: bool = False) -> str:
        value = self._value(name)
        if value is None or (value == "" and not allow_empty):
            self._problems.append(f"{name} is required")
            return ""
        return value

    def optional(self, name: str, default: str) -> str:
        value = self._value(name)
        return default if value is None or value == "" else value

    def database(self) -> dict:
        """SQLite needs nothing. PostgreSQL needs the connection details, and DB_ENGINE=postgresql
        is the only change required to move to a server."""
        engine = self.choice("DB_ENGINE", default="SQLITE3", choices=DB_ENGINES)
        if engine == "SQLITE3":
            name = self.optional("DB_NAME", default="db.sqlite3")
            return {
                "db_engine": engine, "db_name": str(BASE_DIR / name),
                "db_user": "", "db_password": Secret(""), "db_host": "", "db_port": "",
            }
        return {
            "db_engine": engine,
            "db_name": self.required("DB_NAME"),
            "db_user": self.required("DB_USER"),
            "db_password": Secret(self.required("DB_PASSWORD", allow_empty=True)),
            "db_host": self.required("DB_HOST"),
            "db_port": self.required("DB_PORT"),
        }

    def email(self, debug: bool) -> dict:
        """Mail server and password reset link. A mail server needs a sender address; the reset link must be https
        (http only while DEBUG, for a local frontend)."""
        host = self.optional("EMAIL_HOST", default="")
        sender = self.optional("EMAIL_FROM", default="")
        if host and not sender:
            self._problems.append("EMAIL_FROM is required when EMAIL_HOST is set")
        reset_url = self.optional("PASSWORD_RESET_URL", default="")
        schemes = ("https://", "http://") if debug else ("https://",)
        if reset_url and not reset_url.lower().startswith(schemes):
            self._problems.append("PASSWORD_RESET_URL must start with https://" + (" or http://" if debug else ""))
        return {
            "email_host": host,
            "email_port": self.integer("EMAIL_PORT", default=587, minimum=1, maximum=65535),
            "email_host_user": self.optional("EMAIL_HOST_USER", default=""),
            "email_host_password": Secret(self.optional("EMAIL_HOST_PASSWORD", default="")),
            "email_use_tls": self.boolean("EMAIL_USE_TLS", default=True),
            "email_from": sender,
            "password_reset_url": reset_url,
            "password_reset_minutes": self.integer("PASSWORD_RESET_MINUTES", default=60, minimum=5, maximum=1440),
        }

    def secret_key(self, debug: bool) -> Secret:
        value = self.required("SECRET_KEY")
        if value and not debug and len(value) < MINIMUM_SECRET_KEY_LENGTH:
            self._problems.append(f"SECRET_KEY must be at least {MINIMUM_SECRET_KEY_LENGTH} characters")
        return Secret(value)

    def boolean(self, name: str, default: bool) -> bool:
        value = self._value(name)
        if value is None or value == "":
            return default
        if value.lower() in ("true", "false"):
            return value.lower() == "true"
        self._problems.append(f"{name} must be true or false")
        return default

    def integer(self, name: str, default: int, minimum: int, maximum: int) -> int:
        value = self._value(name)
        if value is None or value == "":
            return default
        return self._parse_integer(name, value, default, minimum, maximum)

    def decimal(self, name: str) -> Decimal | None:
        """A price such as 0.30. Unset = None. Must be a plain number, zero or more."""
        value = self._value(name)
        if value is None or value == "":
            return None
        try:
            number = Decimal(value)
        except InvalidOperation:
            self._problems.append(f"{name} must be a number")
            return None
        if not number.is_finite() or number < 0:
            self._problems.append(f"{name} must be zero or more")
            return None
        return number

    def require_prices_together(self, values: "Configurations") -> None:
        """The three Gemini prices are set together or not at all: a half-set price list would price calls wrongly."""
        prices = (values.gemini_price_input_per_million, values.gemini_price_output_per_million, values.gemini_price_per_thousand_searches)
        if any(price is not None for price in prices) and any(price is None for price in prices):
            self._problems.append(
                "GEMINI_PRICE_INPUT_PER_MILLION, GEMINI_PRICE_OUTPUT_PER_MILLION and GEMINI_PRICE_PER_THOUSAND_SEARCHES must all be set together"
            )

    def optional_integer(self, name: str, minimum: int) -> int | None:
        value = self._value(name)
        if value is None or value == "":
            return None
        return self._parse_integer(name, value, None, minimum, None)

    def _parse_integer(
        self, name: str, value: str, default: int | None, minimum: int, maximum: int | None
    ) -> int | None:
        if not value.lstrip("-").isdigit():
            self._problems.append(f"{name} must be an integer")
            return default
        number = int(value)
        if number >= minimum and (maximum is None or number <= maximum):
            return number
        bound = f"{minimum} or more" if maximum is None else f"between {minimum} and {maximum}"
        self._problems.append(f"{name} must be {bound}")
        return default

    def currency(self, name: str, default: str) -> str:
        value = self.optional(name, default).upper()
        if len(value) != 3 or not value.isascii() or not value.isalpha():
            self._problems.append(f"{name} must be a three letter currency code such as USD")
        return value

    def choice(self, name: str, default: str, choices: tuple[str, ...]) -> str:
        value = self.optional(name, default).upper()
        if value not in choices:
            self._problems.append(f"{name} must be one of {', '.join(choices)}")
            return default
        return value

    def text_list(self, name: str, default: list[str]) -> list[str]:
        value = self._value(name)
        if value is None:
            return default
        return [item.strip() for item in value.split(",") if item.strip()]


def read_from_environment(name: str) -> str | None:
    """Reads from the process environment, then from a local .env file (python-decouple)."""
    return config(name, default=None)


configurations = Configurations.from_reader(read_from_environment)
