from dataclasses import dataclass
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
    apollo_api_key: Secret
    gleif_base_url: str
    identity_confidence_threshold: int
    max_source_queries_per_run: int
    redis_url: Secret
    gemini_max_calls_per_minute: int
    research_max_runs_per_user_per_day: int
    research_max_runs_per_day: int
    research_step_max_attempts: int
    upload_max_mb: int
    log_level: str
    media_root: str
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
            apollo_api_key=Secret(loader.optional("APOLLO_API_KEY", default="")),
            gleif_base_url=loader.optional("GLEIF_BASE_URL", default=""),
            identity_confidence_threshold=loader.integer(
                "IDENTITY_CONFIDENCE_THRESHOLD", default=95, minimum=0, maximum=100
            ),
            max_source_queries_per_run=loader.integer("MAX_SOURCE_QUERIES_PER_RUN", default=20, minimum=1, maximum=500),
            redis_url=Secret(loader.optional("REDIS_URL", default="")),
            gemini_max_calls_per_minute=loader.integer("GEMINI_MAX_CALLS_PER_MINUTE", default=30, minimum=1, maximum=100000),
            research_max_runs_per_user_per_day=loader.integer("RESEARCH_MAX_RUNS_PER_USER_PER_DAY", default=50, minimum=1, maximum=100000),
            research_max_runs_per_day=loader.integer("RESEARCH_MAX_RUNS_PER_DAY", default=500, minimum=1, maximum=1000000),
            research_step_max_attempts=loader.integer("RESEARCH_STEP_MAX_ATTEMPTS", default=3, minimum=1, maximum=10),
            upload_max_mb=loader.integer("UPLOAD_MAX_MB", default=10, minimum=1, maximum=100),
            log_level=loader.choice("LOG_LEVEL", default="INFO", choices=LOG_LEVELS),
            media_root=loader.optional("MEDIA_ROOT", default=str(BASE_DIR / "media")),
        )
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
