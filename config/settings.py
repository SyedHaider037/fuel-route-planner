"""Django settings for the fuel route API."""

import os
import re
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")  # real environment variables win over .env


def env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name, "").strip().lower()
    if not raw:
        return default
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    raise ImproperlyConfigured(f"{name} must be true or false, got {raw!r}.")


def env_positive_float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        value = float("nan")
    if not value > 0:  # also rejects NaN
        raise ImproperlyConfigured(f"{name} must be a positive number, got {raw!r}.")
    return value


DEBUG = env_bool("DJANGO_DEBUG", False)

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured("DJANGO_SECRET_KEY is required when DJANGO_DEBUG is off.")
    SECRET_KEY = "django-insecure-local-debug-only"

ALLOWED_HOSTS = [h.strip() for h in os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h.strip()]

# OpenRouteService. A missing key fails only the requests that need it, not startup.
ORS_API_KEY = os.environ.get("ORS_API_KEY", "")
ORS_TIMEOUT_SECONDS = env_positive_float("ORS_TIMEOUT_SECONDS", 15)

# Fuel plan (see docs/REQUIREMENTS.md A6, F9).
FUEL_RANGE_MILES = env_positive_float("FUEL_RANGE_MILES", 500)
FUEL_MPG = env_positive_float("FUEL_MPG", 10)
STOP_CORRIDOR_MILES = env_positive_float("STOP_CORRIDOR_MILES", 10)

# No admin, auth, sessions or models: the API is stateless and reads its stop data from files.
INSTALLED_APPS = [
    "rest_framework",
    "fuel",
]

MIDDLEWARE = [
    "django.middleware.gzip.GZipMiddleware",  # route lines are large; responses hold no secrets (no BREACH risk)
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {"context_processors": ["django.template.context_processors.request"]},
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES: dict = {}

# Requests per client IP, e.g. "30/min" (DRF format: a number, "/", then s, min, hour or day).
API_THROTTLE_RATE = os.environ.get("API_THROTTLE_RATE", "").strip() or "30/min"
if not re.fullmatch(r"[1-9]\d*/(s|sec|m|min|h|hour|d|day)", API_THROTTLE_RATE):
    raise ImproperlyConfigured(f"API_THROTTLE_RATE must look like 30/min, not {API_THROTTLE_RATE!r}.")

REST_FRAMEWORK = {
    # No auth app is installed, so DRF must not try to build a user.
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": [],
    "UNAUTHENTICATED_USER": None,
    "EXCEPTION_HANDLER": "fuel.api_errors.exception_handler",
    "DEFAULT_THROTTLE_CLASSES": ["rest_framework.throttling.AnonRateThrottle"],
    "DEFAULT_THROTTLE_RATES": {"anon": API_THROTTLE_RATE},
    # shortcut: the client IP is REMOTE_ADDR, so X-Forwarded-For cannot be spoofed to dodge the limit; behind a
    # reverse proxy every client shares the proxy's IP, so set NUM_PROXIES to the number of proxies there.
    "NUM_PROXIES": 0,
}

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = False
USE_TZ = True
