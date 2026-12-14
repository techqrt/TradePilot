"""Django settings for TradePilot. Every environment-specific value comes from `tradepilot.config`."""

from datetime import timedelta

from corsheaders.defaults import default_headers

from tradepilot.config import BASE_DIR, configurations
from tradepilot.constants import Constants

SECRET_KEY = configurations.secret_key.reveal()
DEBUG = configurations.debug
ALLOWED_HOSTS = configurations.allowed_hosts

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "rest_framework_simplejwt",
    "drf_spectacular",
    "corsheaders",
    "tradepilot_apps.common",
    "tradepilot_apps.accounts",
    "tradepilot_apps.companies",
    "tradepilot_apps.dictionary",
    "tradepilot_apps.evidence",
    "tradepilot_apps.intake",
    "tradepilot_apps.research",
    "tradepilot_apps.events",
    "tradepilot_apps.tanshu",
    "tradepilot_apps.scoring",
    "tradepilot_apps.notes_actions",
    "tradepilot_apps.activity_log",
]

AUTH_USER_MODEL = "accounts.User"

MIDDLEWARE = [
    "tradepilot_apps.common.middleware.RequestIdMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "tradepilot_apps.accounts.middleware.AdminLoginThrottleMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "tradepilot_apps.activity_log.middleware.ActivityRequestMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "tradepilot.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "tradepilot.wsgi.application"
ASGI_APPLICATION = "tradepilot.asgi.application"

# SQLite for development, PostgreSQL on the server: switch with DB_ENGINE, no code change.
# The models avoid anything database-specific (see docs/tables.md, "Portability rules").
if configurations.db_engine == "POSTGRESQL":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": configurations.db_name,
            "USER": configurations.db_user,
            "PASSWORD": configurations.db_password.reveal(),
            "HOST": configurations.db_host,
            "PORT": configurations.db_port,
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": configurations.db_name,
            # IMMEDIATE takes the write lock up front, which avoids "database is locked" errors
            # when a transaction starts as a read and later writes.
            "OPTIONS": {"transaction_mode": "IMMEDIATE", "timeout": 20},
        }
    }

# Argon2 first; PBKDF2 stays so any hash made by Django's default can still be checked.
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "static"
MEDIA_URL = "/media/"
MEDIA_ROOT = configurations.media_root
DATA_UPLOAD_MAX_MEMORY_SIZE = configurations.upload_max_mb * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = DATA_UPLOAD_MAX_MEMORY_SIZE

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_AUTHENTICATION_CLASSES": ("rest_framework_simplejwt.authentication.JWTAuthentication",),
    "DEFAULT_PERMISSION_CLASSES": ("rest_framework.permissions.IsAuthenticated",),
    "EXCEPTION_HANDLER": "tradepilot_apps.common.exception_handler.api_exception_handler",
    # ASSUMPTION (rates are not in the brief): 10 attempts a minute per address, 5 per account.
    "DEFAULT_THROTTLE_RATES": {
        "login_ip": "10/min", "login_email": "5/min", "password_change": "5/min", "register_ip": "5/hour",
        "admin_login_ip": "10/min", "admin_login_account": "5/min",  # the admin site signs in with the same passwords
        "password_forgot_ip": "5/hour", "password_forgot_email": "3/hour", "password_reset_ip": "10/hour",
    },
    # 0 = use the connecting address only, so a client cannot dodge the per-address throttle by sending an
    # X-Forwarded-For header. Behind a reverse proxy, set this to the number of proxies at deployment.
    "NUM_PROXIES": configurations.num_proxies,
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=configurations.jwt_access_minutes),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=configurations.jwt_refresh_days),
    "AUTH_HEADER_TYPES": ("Bearer",),
    "USER_ID_FIELD": "user_id",
    "USER_ID_CLAIM": "user_id",
    # Login records last_login itself (and updated_at); refresh tokens are tracked in accounts.tokens.
    "UPDATE_LAST_LOGIN": False,
    # Adds a hash of the stored password hash to each token, so changing the password stops every access
    # token issued before the change (refresh tokens are revoked separately).
    "CHECK_REVOKE_TOKEN": True,
}

SPECTACULAR_SETTINGS = {
    "TITLE": "TradePilot API",
    "DESCRIPTION": "Evidence-backed customer intelligence and sales follow-up for Tanshu Vaidik.",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "SCHEMA_PATH_PREFIX": r"/api/v1",
    # Several fields share the same allowed values (priority and influence level, channel and preferred channel):
    # name each shared set once so the generated schema does not invent names.
    "ENUM_NAME_OVERRIDES": {
        "PriorityEnum": "tradepilot_apps.common.models.Priority",
        "ChannelEnum": "tradepilot_apps.common.models.Channel",
    },
}

# Shared cache. With Redis configured the login/register throttle counters are shared by every web process; without it
# each process counts alone (fine for one development server).
if configurations.redis_url:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": configurations.redis_url.reveal()}}

# Research queue (Celery). Redis in production; in development without Redis the queue is a local folder, which works
# across the server, worker and beat processes but handles one worker only. In production without REDIS_URL research does
# not run: nothing is enqueued and the sweeper picks the runs up once Redis is configured.
RESEARCH_QUEUE_AVAILABLE = bool(configurations.redis_url) or DEBUG
CELERY_BROKER_URL = configurations.redis_url.reveal() or ("filesystem://" if DEBUG else "memory://")
_BROKER_FOLDER = str(BASE_DIR / ".celery_broker")
if DEBUG and not configurations.redis_url:
    (BASE_DIR / ".celery_broker" / "control").mkdir(parents=True, exist_ok=True)  # the development queue is this folder
CELERY_BROKER_TRANSPORT_OPTIONS = (
    {"visibility_timeout": 900} if configurations.redis_url
    else {
        "data_folder_in": _BROKER_FOLDER, "data_folder_out": _BROKER_FOLDER, "store_processed": False,
        "control_folder": _BROKER_FOLDER + "/control",
    }
)
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_TASK_SERIALIZER = "json"
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TIMEZONE = "UTC"
CELERY_WORKER_HIJACK_ROOT_LOGGER = False  # keep our LOGGING (request ids, no payloads)
# Delivery is at least once: a task is acknowledged after it finishes, a lost worker's task is redelivered, and every
# task is idempotent (it claims its step in the database first). One task at a time per worker slot.
CELERY_TASK_ACKS_LATE = True
CELERY_TASK_REJECT_ON_WORKER_LOST = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_SOFT_TIME_LIMIT = 90
CELERY_TASK_TIME_LIMIT = 120
CELERY_TASK_DEFAULT_QUEUE = "research_interactive"
CELERY_BEAT_SCHEDULE = {
    "research-sweep": {"task": "research.sweep", "schedule": 60.0, "options": {"queue": "research_bulk"}},
}

# Email (password reset links). A mail server from the environment; without one, DEBUG writes each email to a file in
# `sent_emails/` (git-ignored) and a server sends nothing (the forgot-password endpoint then logs that email is not set up).
if configurations.email_host:
    EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
elif DEBUG:
    EMAIL_BACKEND = "django.core.mail.backends.filebased.EmailBackend"
    EMAIL_FILE_PATH = str(BASE_DIR / "sent_emails")
else:
    EMAIL_BACKEND = "django.core.mail.backends.dummy.EmailBackend"
EMAIL_READY = bool(configurations.email_host) or DEBUG
EMAIL_HOST = configurations.email_host
EMAIL_PORT = configurations.email_port
EMAIL_HOST_USER = configurations.email_host_user
EMAIL_HOST_PASSWORD = configurations.email_host_password.reveal()
EMAIL_USE_TLS = configurations.email_use_tls
EMAIL_TIMEOUT = 10
DEFAULT_FROM_EMAIL = configurations.email_from or "TradePilot <no-reply@localhost>"
PASSWORD_RESET_URL = configurations.password_reset_url
PASSWORD_RESET_TIMEOUT = configurations.password_reset_minutes * 60  # used by Django's reset token generator

CORS_ALLOWED_ORIGINS = configurations.cors_allowed_origins
CORS_ALLOW_HEADERS = (*default_headers, Constants.request_id_header)
CORS_EXPOSE_HEADERS = [Constants.request_id_header]
CSRF_TRUSTED_ORIGINS = configurations.csrf_trusted_origins
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {
        "request_id": {"()": "tradepilot_apps.common.request_context.RequestIdFilter"},
    },
    "formatters": {
        "standard": {"format": "%(asctime)s %(levelname)s [%(request_id)s] %(name)s: %(message)s"},
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "standard",
            "filters": ["request_id"],
        },
    },
    "root": {"handlers": ["console"], "level": configurations.log_level},
    "loggers": {
        "django.request": {"handlers": ["console"], "level": "WARNING", "propagate": False},
        # A bad Host header is answered 400 (django.request logs that line); its own traceback adds nothing.
        "django.security.DisallowedHost": {"handlers": [], "propagate": False},
        # These log the full address of every request they make (a company's pages, the provider's endpoint): keep them quiet.
        "httpx": {"level": "WARNING"},
        "httpcore": {"level": "WARNING"},
        "google_genai": {"level": "WARNING"},
    },
}
