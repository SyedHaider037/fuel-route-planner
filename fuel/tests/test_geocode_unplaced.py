import csv
from io import StringIO
from unittest import mock

import pytest
from django.core.management import CommandError, call_command
from django.test import override_settings

from .test_prepare import HEADER, row, write_census


def response(status=200, features=()):
    resp = mock.Mock(status_code=status)
    resp.json.return_value = {"features": list(features)}
    return resp


def town(state, lng, lat, label=None):
    label = label or {"VA": "Raphine, VA, USA"}.get(state, f"Elsewhere, {state}, USA")
    return {"geometry": {"coordinates": [lng, lat]}, "properties": {"region_a": state, "label": label}}


@pytest.fixture
def sources(tmp_path):
    prices, census, cousubs = tmp_path / "prices.csv", tmp_path / "places.txt", tmp_path / "cousubs.txt"
    with open(prices, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=HEADER)
        writer.writeheader()
        writer.writerows([row("1", address="A", city="Placed", state="TX"), row("2", address="B", city="Raphine", state="VA"),
                          row("3", address="C", city="Raphine", state="VA"), row("4", address="D", city="Doswell", state="VA")])
    write_census(census, [("TX", "Placed city", 1, 31.0, -97.0)])
    write_census(cousubs, [])
    return {"prices": prices, "census": census, "cousubs": cousubs, "fallbacks": tmp_path / "fallback_places.csv",
            "pause": 0}


def run(sources):
    stdout = StringIO()
    call_command("geocode_unplaced", stdout=stdout, **sources)
    return stdout.getvalue()


def read(path):
    with open(path, newline="", encoding="utf-8") as f:
        return [(r["city"], r["state"], r["lat"], r["lng"]) for r in csv.DictReader(f)]


@override_settings(ORS_API_KEY="test-key")
def test_geocodes_each_unplaced_town_once_and_only_in_its_state(sources):
    replies = [response(features=[town("WV", -80.0, 38.0), town("VA", -79.23, 37.93, "Raphine, VA, USA")]),
               response(features=[town("MD", -76.0, 39.0)])]
    with mock.patch("fuel.ors.requests.request", side_effect=replies) as get:
        out = run(sources)

    assert get.call_count == 2  # Raphine (two stops) once, Doswell once, Placed not at all
    first = get.call_args_list[0].kwargs
    assert first["params"]["text"] == "Raphine, VA"
    assert first["params"]["boundary.country"] == "USA"
    assert first["headers"] == {"Authorization": "test-key"}
    assert read(sources["fallbacks"]) == [("Raphine", "VA", "37.93", "-79.23")]
    assert "Doswell, VA" in out
    assert "test-key" not in out


@override_settings(ORS_API_KEY="test-key")
def test_stops_on_rate_limit_keeps_results_and_resumes(sources):
    with mock.patch("fuel.ors.requests.request", side_effect=[response(features=[town("VA", -79.23, 37.93)]),
                                                          response(status=429)]):
        with pytest.raises(CommandError, match="HTTP 429"):
            run(sources)
    assert read(sources["fallbacks"]) == [("Raphine", "VA", "37.93", "-79.23")]

    with mock.patch("fuel.ors.requests.request",
                    return_value=response(features=[town("VA", -77.45, 37.85, "Doswell, VA, USA")])) as get:
        run(sources)
    assert get.call_count == 1  # only Doswell is left
    assert read(sources["fallbacks"])[-1] == ("Doswell", "VA", "37.85", "-77.45")


@override_settings(ORS_API_KEY="")
def test_needs_an_api_key(sources):
    with pytest.raises(CommandError, match="ORS_API_KEY is not set"):
        run(sources)


@pytest.mark.parametrize("city, label, ok", [
    ("Pryor", "Pryor Creek, OK, USA", True),
    ("Ellabell", "Ellabelle, GA, USA", True),
    ("St Louis", "Saint Louis, MO, USA", True),
    ("Bois D Arc", "Des Arc, MO, USA", False),
    ("Sawyer", "K. I. Sawyer, MI, USA", False),
])
def test_same_town(city, label, ok):
    from fuel.management.commands.geocode_unplaced import same_town
    assert same_town(city, label) is ok


@override_settings(ORS_API_KEY="test-key")
def test_skips_a_result_with_another_town_name(sources):
    replies = [response(features=[town("VA", -78.0, 37.0, "Other Place, VA, USA"), town("VA", -79.23, 37.93)]),
               response(features=[])]
    with mock.patch("fuel.ors.requests.request", side_effect=replies):
        run(sources)
    assert read(sources["fallbacks"]) == [("Raphine", "VA", "37.93", "-79.23")]
