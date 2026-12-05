import pytest
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from config.settings import env_bool, env_positive_float


def test_tests_use_pinned_values():
    assert settings.FUEL_RANGE_MILES == 500
    assert settings.FUEL_MPG == 10
    assert settings.STOP_CORRIDOR_MILES == 10
    assert settings.START_TANK_FREE is True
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
