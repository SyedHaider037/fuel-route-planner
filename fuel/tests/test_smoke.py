from django.apps import apps


def test_fuel_app_is_installed():
    assert apps.is_installed("fuel")
