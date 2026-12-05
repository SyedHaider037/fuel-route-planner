import runpy
from pathlib import Path

import pytest
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from config.settings import env_bool, env_positive_float


def test_tests_use_pinned_values():
    assert settings.FUEL_RANGE_MILES == 500
    assert settings.FUEL_MPG == 10
    assert settings.STOP_CORRIDOR_MILES == 10
    assert settings.DEBUG is False
    assert settings.ORS_API_KEY == ""


@pytest.mark.parametrize("raw, expected", [("", True), ("false", False), ("0", False), ("TRUE", True), ("on", True)])
def test_env_bool(monkeypatch, raw, expected):
    monkeypatch.setenv("X_FLAG", raw)
    assert env_bool("X_FLAG", True) is expected


def test_env_bool_rejects_junk(monkeypatch):
    monkeypatch.setenv("X_FLAG", "maybe")
    with pytest.raises(ImproperlyConfigured):
        env_bool("X_FLAG", True)


@pytest.mark.parametrize("raw", ["0", "-5", "abc", "nan"])
def test_env_positive_float_rejects_bad_values(monkeypatch, raw):
    monkeypatch.setenv("X_NUM", raw)
    with pytest.raises(ImproperlyConfigured):
        env_positive_float("X_NUM", 1)


def test_env_positive_float_reads_value(monkeypatch):
    monkeypatch.setenv("X_NUM", "12.5")
    assert env_positive_float("X_NUM", 1) == 12.5


def load_settings():
    """Run config/settings.py afresh (real environment variables win over any .env)."""
    return runpy.run_path(str(Path(settings.BASE_DIR) / "config" / "settings.py"))


@pytest.mark.parametrize("rate", ["30", "30/minute-ish", "0/min", "abc/min"])
def test_a_bad_throttle_rate_is_refused(rate, monkeypatch):
    monkeypatch.setenv("API_THROTTLE_RATE", rate)
    monkeypatch.setenv("DJANGO_SECRET_KEY", "x")
    with pytest.raises(ImproperlyConfigured, match="API_THROTTLE_RATE"):
        load_settings()


def test_the_throttle_rate_is_read_from_the_environment(monkeypatch):
    monkeypatch.setenv("API_THROTTLE_RATE", "5/hour")
    monkeypatch.setenv("DJANGO_SECRET_KEY", "x")
    assert load_settings()["REST_FRAMEWORK"]["DEFAULT_THROTTLE_RATES"] == {"anon": "5/hour"}
