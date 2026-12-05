"""POST /api/route/ end to end through Django, with ORS mocked and a small synthetic stop index (T6)."""

import json
from unittest import mock

import pytest
from django.test import override_settings

from fuel import ors, trip

from .test_trip import ROUTE, STOPS, ok

URL = "/api/route/"


@pytest.fixture
def ors_call():
    with override_settings(ORS_API_KEY="test-key"), \
            mock.patch.object(ors.requests, "request", return_value=ok(ROUTE)) as call, \
            mock.patch.object(trip, "get_stop_index", return_value=STOPS):
        yield call


def post(client, body):
    raw = body if isinstance(body, str) else json.dumps(body)
    return client.post(URL, raw, content_type="application/json")


def test_happy_path_returns_the_full_response(client, ors_call):
    response = post(client, {"start": "Amarillo, TX", "finish": "Memphis, TN"})
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"start", "finish", "route", "fuel_stops", "total_gallons", "total_fuel_cost", "assumptions"}
    assert set(body["start"]) == {"query", "lat", "lng"}
    assert set(body["route"]) == {"distance_miles", "geometry"}
    assert body["route"]["geometry"]["coordinates"] == [[-100.0, 35.0], [-90.0, 35.0]]
    [stop] = body["fuel_stops"]
    assert set(stop) == {"id", "name", "address", "city", "state", "lat", "lng", "mile", "price_per_gallon",
                         "gallons", "cost"}
    assert (stop["name"], stop["gallons"], stop["cost"]) == ("CHEAP", 10.0, 30.0)
    assert (body["total_gallons"], body["total_fuel_cost"]) == (10.0, 30.0)
    assert ors_call.call_count == 1  # N1: "City, ST" input costs one ORS call


@pytest.mark.parametrize("body, message", [
    ({"finish": "Dallas, TX"}, "'start' is required"),
    ({"start": "", "finish": "Dallas, TX"}, "'start' is required"),
    ({"start": "   ", "finish": "Dallas, TX"}, "'start' is required"),
    ({"start": "Chicago, IL", "finish": 42}, "'finish' is required"),
    ({"start": "Chicago, IL", "finish": None}, "'finish' is required"),
    ({"start": "x" * 201, "finish": "Dallas, TX"}, "at most 200 characters"),
    ([1, 2], "must be a JSON object"),
    ({"start": "Chicago, IL", "finish": "chicago, il"}, "same place"),
])
def test_invalid_input_is_a_400(client, ors_call, body, message):
    response = post(client, body)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_REQUEST"
    assert message in response.json()["error"]["message"]
    ors_call.assert_not_called()
