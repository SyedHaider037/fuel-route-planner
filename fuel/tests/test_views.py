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
    assert list(body) == ["summary", "start", "finish", "start_tank", "fuel_stops", "assumptions", "meta", "map_url",
                          "route"]  # summary first, the large route line last
    assert body["summary"] == {"distance_miles": 600.0, "total_gallons": 60.0, "total_fuel_cost": 171.67,
                               "fuel_stop_count": 1}
    assert body["meta"]["ors_calls"] == 1 and body["meta"]["cached"] is False
    assert body["map_url"] == "http://testserver/?start=Amarillo%2C+TX&finish=Memphis%2C+TN"
    assert set(body["start"]) == {"query", "lat", "lng"}
    assert set(body["route"]) == {"distance_miles", "geometry"}
    assert body["route"]["geometry"]["coordinates"] == [[-100.0, 35.0], [-90.0, 35.0]]
    [stop] = body["fuel_stops"]
    assert set(stop) == {"id", "name", "address", "city", "state", "lat", "lng", "mile", "distance_from_route_miles",
                         "detour_miles", "detour_cost", "price_per_gallon", "gallons", "cost"}
    assert (stop["name"], stop["gallons"], stop["cost"]) == ("CHEAP", 10.0, 30.0)
    assert (body["summary"]["total_gallons"], body["summary"]["total_fuel_cost"]) == (60.0, 171.67)  # 10 gal bought + the 50-gal starting tank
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


# One test per row of the error table (REQUIREMENTS F12).

@pytest.mark.parametrize("raw", ["{not json", "[1, 2", '{"start": NaN, "finish": "Dallas, TX"}'])
def test_malformed_json_is_a_400(client, ors_call, raw):
    response = post(client, raw)
    assert response.status_code == 400
    assert response.json()["error"] == {"code": "INVALID_REQUEST", "message": "Request body is not valid JSON."}


def test_empty_body_is_a_400(client, ors_call):
    response = post(client, "")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_REQUEST"


def test_form_body_is_a_415_in_our_shape(client, ors_call):
    response = client.post(URL, {"start": "Chicago, IL", "finish": "Dallas, TX"})
    assert response.status_code == 415
    assert response.json()["error"]["code"] == "INVALID_REQUEST"


def test_get_is_a_405_in_our_shape(client):
    response = client.get(URL)
    assert response.status_code == 405
    assert response.json()["error"]["code"] == "METHOD_NOT_ALLOWED"


def ors_reply(status, body):
    resp = mock.Mock(status_code=status)
    resp.json.return_value = body
    return resp


@pytest.mark.parametrize("reply, status, code", [
    (ors_reply(200, {"features": []}), 422, "LOCATION_NOT_FOUND"),          # geocoder finds nothing
])
def test_location_not_found(client, ors_call, reply, status, code):
    ors_call.return_value = reply
    response = post(client, {"start": "Atlantis Lost City", "finish": "Dallas, TX"})
    assert (response.status_code, response.json()["error"]["code"]) == (status, code)
    assert "Atlantis Lost City" in response.json()["error"]["message"]


def test_no_route(client, ors_call):
    ors_call.return_value = ors_reply(404, {"error": {"code": 2009, "message": "Route could not be found"}})
    response = post(client, {"start": "Amarillo, TX", "finish": "Memphis, TN"})
    assert (response.status_code, response.json()["error"]["code"]) == (422, "NO_ROUTE")


def test_no_fuel_in_range(client, ors_call):
    with override_settings(FUEL_RANGE_MILES=200):
        response = post(client, {"start": "Amarillo, TX", "finish": "Memphis, TN"})
    assert (response.status_code, response.json()["error"]["code"]) == (422, "NO_FUEL_IN_RANGE")
    assert "after mile" in response.json()["error"]["message"]


def test_upstream_timeout(client, ors_call):
    ors_call.side_effect = ors.requests.Timeout()
    response = post(client, {"start": "Amarillo, TX", "finish": "Memphis, TN"})
    assert (response.status_code, response.json()["error"]["code"]) == (504, "UPSTREAM_TIMEOUT")


@pytest.mark.parametrize("reply", [ors_reply(500, {}), ors_reply(429, {"error": "Rate limit exceeded"}),
                                   ors_reply(200, {"unexpected": True})])
def test_upstream_error(client, ors_call, reply):
    ors_call.return_value = reply
    response = post(client, {"start": "Amarillo, TX", "finish": "Memphis, TN"})
    assert (response.status_code, response.json()["error"]["code"]) == (502, "UPSTREAM_ERROR")
    assert "test-key" not in response.content.decode()


def test_free_text_without_an_api_key_is_a_clear_503(client, ors_call):
    with override_settings(ORS_API_KEY=""):
        response = post(client, {"start": "1600 Pennsylvania Ave, Washington, DC", "finish": "Memphis, TN"})
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "GEOCODER_UNAVAILABLE"
    ors_call.assert_not_called()


def test_unexpected_error_is_a_logged_500(client, ors_call, caplog):
    with mock.patch.object(trip, "plan_fuel", side_effect=ZeroDivisionError("secret detail")):
        response = post(client, {"start": "Amarillo, TX", "finish": "Memphis, TN"})
    assert response.status_code == 500
    assert response.json()["error"] == {"code": "INTERNAL_ERROR", "message": "Unexpected server error."}
    assert "secret detail" not in response.content.decode()
    assert "Unexpected error while planning a route" in caplog.text


def test_map_page(client):
    response = client.get("/")
    assert response.status_code == 200
    page = response.content.decode()
    assert 'id="map"' in page and 'fetch("/api/route/"' in page
    assert "sha256-20nQCchB9co0qIjJZRGuk2/Z9VM+kNiyxNV1lvTlZBo=" in page  # Leaflet pinned with integrity


def test_map_page_is_get_only(client):
    assert client.post("/").status_code == 405


def test_responses_are_gzipped_when_the_client_accepts_it(client, ors_call):
    response = client.post("/api/route/", {"start": "Amarillo, TX", "finish": "Memphis, TN"},
                           content_type="application/json", HTTP_ACCEPT_ENCODING="gzip")
    assert response.status_code == 200
    assert response["Content-Encoding"] == "gzip"


def test_requests_beyond_the_rate_are_throttled(client):
    # The rate comes from API_THROTTLE_RATE (pinned to 30/min for tests). The cache is cleared before each test.
    for _ in range(30):
        assert post(client, {"start": "Chicago, IL"}).status_code == 400  # counted even when the request is bad
    response = post(client, {"start": "Chicago, IL"})
    assert response.status_code == 429
    assert response.json()["error"]["code"] == "THROTTLED"
    assert int(response["Retry-After"]) > 0
