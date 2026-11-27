"""Django settings for the PayGuard academic prototype.

Configuration is environment driven; no secrets are stored in this file.
Copy ``.env.example`` to ``.env`` and fill in the values, or export the
variables in your shell.  SQLite is used by default; PostgreSQL can be selected
with ``PAYGUARD_DB_ENGINE=postgres``.
"""

from __future__ import annotations

import os
import warnings
from pathlib import Path

from django.core.management.utils import get_random_secret_key

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    """Minimal .env loader (KEY=VALUE, # comments).

    The project's own ``.env`` takes precedence over variables already present in
    the shell. This keeps the documented local setup predictable: editing .env is
    enough to change the demo password or database settings, even if an unrelated
    value with the same name exists in the operating-system environment. Rename or
    remove .env when you want the shell environment to win (e.g. on a server).
    """
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            os.environ[key] = value


_load_dotenv(BASE_DIR / ".env")


def env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    return default if value is None or value == "" else value


def env_bool(name: str, default: bool = False) -> bool:
    return str(env(name, str(default))).strip().lower() in {"1", "true", "yes", "on"}


def env_list(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in (env(name, default) or "").split(",") if item.strip()]


SECRET_KEY = env("DJANGO_SECRET_KEY")
if not SECRET_KEY:
    SECRET_KEY = get_random_secret_key()
    warnings.warn(
        "DJANGO_SECRET_KEY is not set; using an ephemeral key. Sessions will be "
        "invalidated on restart. Copy .env.example to .env and set a key.",
        stacklevel=2,
    )

DEBUG = env_bool("DJANGO_DEBUG", True)
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "127.0.0.1,localhost")
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "core",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "core" / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "core.context_processors.payguard_context",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# ---------------------------------------------------------------------------
# Database: SQLite by default, PostgreSQL ready through environment variables.
# ---------------------------------------------------------------------------
if (env("PAYGUARD_DB_ENGINE", "sqlite") or "sqlite").lower() == "postgres":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": env("PAYGUARD_DB_NAME", "payguard"),
            "USER": env("PAYGUARD_DB_USER", "payguard"),
            "PASSWORD": env("PAYGUARD_DB_PASSWORD", ""),
            "HOST": env("PAYGUARD_DB_HOST", "127.0.0.1"),
            "PORT": env("PAYGUARD_DB_PORT", "5432"),
            "CONN_MAX_AGE": 60,
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": Path(env("PAYGUARD_DB_PATH", str(BASE_DIR / "db.sqlite3"))),
            "OPTIONS": {"timeout": 20},
        }
    }

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
     "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-in"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "core" / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "dashboard"
LOGOUT_REDIRECT_URL = "login"

SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = False
SESSION_COOKIE_SECURE = env_bool("PAYGUARD_SECURE_COOKIES", False)
CSRF_COOKIE_SECURE = env_bool("PAYGUARD_SECURE_COOKIES", False)
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"

FILE_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024
DATA_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024

# ---------------------------------------------------------------------------
# PayGuard specific paths and limits
# ---------------------------------------------------------------------------
PAYGUARD_DATA_DIR = Path(env("PAYGUARD_DATA_DIR", str(BASE_DIR / "data")))
PAYGUARD_ARTIFACTS_DIR = Path(env("PAYGUARD_ARTIFACTS_DIR", str(BASE_DIR / "ml" / "artifacts")))
PAYGUARD_REPORTS_DIR = Path(env("PAYGUARD_REPORTS_DIR", str(BASE_DIR / "reports")))
PAYGUARD_MAX_UPLOAD_BYTES = int(env("PAYGUARD_MAX_UPLOAD_BYTES", str(10 * 1024 * 1024)))
PAYGUARD_DEMO_PASSWORD = env("PAYGUARD_DEMO_PASSWORD")
PAYGUARD_DEMO_PREFIX = env("PAYGUARD_DEMO_PREFIX", "PayGuard")
PAYGUARD_ML_ALERT_LIMIT = int(env("PAYGUARD_ML_ALERT_LIMIT", "2000"))

LOGS_DIR = BASE_DIR / "logs"
LOGS_DIR.mkdir(parents=True, exist_ok=True)

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "standard": {"format": "{asctime} {levelname} {name} {message}", "style": "{"},
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "standard"},
        "file": {
            "class": "logging.handlers.RotatingFileHandler",
            "filename": str(LOGS_DIR / "payguard.log"),
            "maxBytes": 2 * 1024 * 1024,
            "backupCount": 3,
            "formatter": "standard",
        },
    },
    "root": {"handlers": ["console", "file"], "level": env("PAYGUARD_LOG_LEVEL", "INFO")},
    "loggers": {
        "django.request": {"handlers": ["console", "file"], "level": "WARNING", "propagate": False},
        "payguard": {"handlers": ["console", "file"], "level": "INFO", "propagate": False},
    },
}
