"""
Django settings for the Forkcast backend.

Machine-specific and secret values live in .env, which is read at startup and
is gitignored. See .env.example for the expected keys.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

ENV_FILE = Path(os.getenv("FORKCAST_ENV_FILE", BASE_DIR / ".env"))
load_dotenv(ENV_FILE)


def env_list(name, default=""):
    """Read a comma-separated environment variable into a list."""
    raw = os.getenv(name, default)
    return [item.strip() for item in raw.split(",") if item.strip()]


# Security
SECRET_KEY = os.environ["SECRET_KEY"]
DEBUG = os.getenv("DEBUG", "False").lower() in {"1", "true", "yes"}
ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", "localhost,127.0.0.1")


# Application definition

INSTALLED_APPS = [
    # Django
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Third party
    "rest_framework",
    "corsheaders",
    # Local
    "users",
    "dining",
    "feedback",
    "recommendations",
    "plates",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "main.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "main.wsgi.application"


# Database

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": os.getenv("SQLITE_PATH", str(BASE_DIR / "db.sqlite3")),
        "OPTIONS": {"timeout": 20},
    }
}

# Authentication

AUTH_USER_MODEL = "users.User"

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]


# Internationalization

LANGUAGE_CODE = "en-us"
TIME_ZONE = "America/Indiana/Indianapolis"
USE_I18N = True
USE_TZ = True


# Static files

STATIC_URL = "static/"


# Uploaded plate photos. Served by Django under /api/media/ so the existing Apache
# /app/api/ proxy rule also covers them.
MEDIA_URL = "/api/media/"
MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", BASE_DIR / "media"))


# Recommendation engine: a review's influence halves every HALF_LIFE_DAYS, and seeded
# synthetic reviews count SYNTHETIC_WEIGHT as much as a real review of the same age.
# Changing either requires `manage.py rebuild_correlations`.
RECOMMENDER = {
    "HALF_LIFE_DAYS": float(os.getenv("RECOMMENDER_HALF_LIFE_DAYS", "60")),
    "SYNTHETIC_WEIGHT": float(os.getenv("RECOMMENDER_SYNTHETIC_WEIGHT", "0.5")),
}

# Optional AI plate-photo assist; the feature is hidden when no key is configured.
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
PLATE_PHOTO_MODEL = os.getenv("PLATE_PHOTO_MODEL", "")

# Optional Giphy search for review GIFs. The key stays server-side (see giphy/api.py).
GIPHY_API_KEY = os.getenv("GIPHY_API_KEY", "")
GIPHY_RATING = os.getenv("GIPHY_RATING", "pg-13")
# Results are cached for an hour and upstream calls are capped per clock hour so
# the configured key stays inside Giphy's request quota (100/hour by default).
GIPHY_CACHE_SECONDS = int(os.getenv("GIPHY_CACHE_SECONDS", "3600"))
GIPHY_HOURLY_BUDGET = int(os.getenv("GIPHY_HOURLY_BUDGET", "100"))


# Default primary key type.
# Set before the first migration: changing it afterwards is a painful migration.
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# Django REST Framework

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
    ],
    # Only views that opt in are throttled (the paid AI photo assist).
    "DEFAULT_THROTTLE_RATES": {"photo_assist": os.getenv("PHOTO_ASSIST_RATE", "30/day")},
}


# Giphy search cache. File-based rather than the default in-memory cache so the
# per-hour request budget is shared by every Gunicorn worker instead of being
# counted once per process.
CACHES = {
    "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"},
    "giphy": {
        "BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
        "LOCATION": os.getenv("GIPHY_CACHE_DIR", str(BASE_DIR / ".cache" / "giphy")),
        "OPTIONS": {"MAX_ENTRIES": 500},
    },
}


# CORS: let the Expo/React frontend call this API from a browser.

CORS_ALLOWED_ORIGINS = env_list("CORS_ALLOWED_ORIGINS")

# Vite forwards browser requests to Django while preserving their frontend origin.
# Trust the local development URLs only in debug mode; deployed origins are explicit.
CSRF_TRUSTED_ORIGINS = env_list(
    "CSRF_TRUSTED_ORIGINS",
    ",".join(
        f"http://{host}:{port}"
        for host in ("localhost", "127.0.0.1")
        for port in (5173, 5174, 5175)
    ) if DEBUG else "",
)


# Email

MAILERS = {
    "default": {
        "BACKEND": "django.core.mail.backends.console.EmailBackend",
    },
}
