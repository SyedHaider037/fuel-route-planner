from unittest import mock

import pytest
from django.test import override_settings

from fuel import ors
from fuel.places import resolve, us_places


@pytest.mark.parametrize("text, lat, lng", [
    ("Chicago, IL", 41.84, -87.68),
    ("  chicago ,  il ", 41.84, -87.68),
    ("St. Louis, MO", 38.64, -90.25),
    ("Saint Louis, MO, USA", 38.64, -90.25),
    ("Edison, NJ", 40.52, -74.37),   # a township, from the county-subdivisions file
])
def test_city_state_is_resolved_locally_without_a_call(text, lat, lng):
    with mock.patch.object(ors.requests, "request") as call:
        place = resolve(text)
    call.assert_not_called()
    assert place.lat == pytest.approx(lat, abs=0.05) and place.lng == pytest.approx(lng, abs=0.05)
    assert place.query == " ".join(text.split())


@pytest.mark.parametrize("text", ["1600 Pennsylvania Ave, Washington, DC", "Nowhereville, TX", "Toronto, ON",
                                  "Chicago Illinois", "60601"])
@override_settings(ORS_API_KEY="test-key")
def test_anything_else_is_geocoded_once(text):
    found = mock.Mock(status_code=200)
    found.json.return_value = {"features": [{"geometry": {"coordinates": [-80.0, 35.0]}}]}
    with mock.patch.object(ors.requests, "request", return_value=found) as call:
        place = resolve(text)
    assert call.call_count == 1
    assert call.call_args.kwargs["params"]["text"] == text
    assert (place.lat, place.lng) == (35.0, -80.0)


def test_places_table_is_loaded_once():
    assert us_places() is us_places()
    assert len(us_places()) > 40_000


@pytest.mark.parametrize("text, lat, lng", [("32.7767,-96.7970", 32.7767, -96.797), (" 40.71 , -74.0 ", 40.71, -74.0)])
def test_lat_lng_text_is_used_as_is_without_a_call(text, lat, lng):
    with mock.patch.object(ors.requests, "request") as call:
        place = resolve(text)
    call.assert_not_called()
    assert (place.lat, place.lng) == (lat, lng)


@pytest.mark.parametrize("text", ["-96.797,32.7767", "51.5,-0.12", "0,0"])  # swapped, London, null island
def test_lat_lng_outside_the_usa_is_not_found(text):
    with mock.patch.object(ors.requests, "request") as call, pytest.raises(ors.LocationNotFound):
        resolve(text)
    call.assert_not_called()
