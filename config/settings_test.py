"""Settings for pytest: the real settings plus a throwaway secret key."""

import os

os.environ.setdefault("DJANGO_SECRET_KEY", "test-only-not-a-secret")

from config.settings import *

# Pin what tests rely on, whatever a developer's .env says, and never use a real ORS key.
DEBUG = False
ORS_API_KEY = ""
FUEL_RANGE_MILES = 500
FUEL_MPG = 10
STOP_CORRIDOR_MILES = 10
REST_FRAMEWORK = {**REST_FRAMEWORK, "DEFAULT_THROTTLE_RATES": {"anon": "30/min"}}
