"""OpenRouteService client, with HTTP mocked (T5)."""

from unittest import mock

import pytest
import requests
from django.test import override_settings

from fuel import ors
from fuel.ors import Location, LocationNotFound, NoRoute, OrsConfigError, OrsError, OrsTimeout

CHICAGO, DALLAS = Location("Chicago, IL", 41.88, -87.63), Location("Dallas, TX", 32.78, -96.80)


def reply(status=200, body=None, bad_json=False):
    resp = mock.Mock(status_code=status)
    if bad_json:
        resp.json.side_effect = ValueError("not json")
    else:
        resp.json.return_value = body
    return resp


def route_body(coords=([-87.63, 41.88], [-96.80, 32.78]), meters=1_556_829.5):
    return {"type": "FeatureCollection",
            "features": [{"geometry": {"type": "LineString", "coordinates": list(coords)},
                          "properties": {"summary": {"distance": meters, "duration": 50000}}}]}


@pytest.fixture(autouse=True)
def api_key():
    with override_settings(ORS_API_KEY="test-key", ORS_TIMEOUT_SECONDS=7):
        yield


def test_directions_request_shape_and_result():
    with mock.patch.object(ors.requests, "request", return_value=reply(body=route_body())) as call:
        route = ors.directions(CHICAGO, DALLAS)
    method, url = call.call_args.args
    assert (method, url) == ("POST", "https://api.heigit.org/openrouteservice/v2/directions/driving-hgv/geojson")
    assert call.call_args.kwargs["json"] == {"coordinates": [[-87.63, 41.88], [-96.80, 32.78]], "instructions": False}
    assert call.call_args.kwargs["headers"] == {"Authorization": "test-key"}
    assert call.call_args.kwargs["timeout"] == 7
    assert route.coordinates == [[-87.63, 41.88], [-96.80, 32.78]]
    assert route.distance_miles == pytest.approx(967.37, abs=0.01)


def test_route_coordinates_are_rounded_to_5_decimals():
    body = route_body(coords=([-87.6312345678, 41.8812345678], [-96.8, 32.78]))
    with mock.patch.object(ors.requests, "request", return_value=reply(body=body)):
        assert ors.directions(CHICAGO, DALLAS).coordinates[0] == [-87.63123, 41.88123]


def test_a_route_line_with_bad_points_is_an_upstream_error():
    with (
        mock.patch.object(ors.requests, "request", return_value=reply(body=route_body(coords=(["x"], [1, 2])))),
        pytest.raises(ors.OrsError),
    ):
        ors.directions(CHICAGO, DALLAS)


def test_timeout():
    with mock.patch.object(ors.requests, "request", side_effect=requests.Timeout()), pytest.raises(OrsTimeout):
        ors.directions(CHICAGO, DALLAS)


def test_connection_error():
    with (
        mock.patch.object(ors.requests, "request", side_effect=requests.ConnectionError("boom")),
        pytest.raises(OrsError) as err,
    ):
        ors.directions(CHICAGO, DALLAS)
    assert not isinstance(err.value, (OrsTimeout, NoRoute))


@pytest.mark.parametrize("status, body", [(500, {"error": "x"}), (429, {"error": "Rate limit exceeded"}),
                                          (403, {"error": "Access denied"}), (400, {"error": {"code": 2003}})])
def test_http_errors_are_upstream_errors(status, body):
    with mock.patch.object(ors.requests, "request", return_value=reply(status, body)), pytest.raises(OrsError) as err:
        ors.directions(CHICAGO, DALLAS)
    assert type(err.value) is OrsError
    assert err.value.status == status
    assert "test-key" not in str(err.value)


@pytest.mark.parametrize("status, code", [(404, 2009), (404, 2010), (400, 2004)])
def test_no_route_answers(status, code):
    with (
        mock.patch.object(ors.requests, "request", return_value=reply(status, {"error": {"code": code}})),
        pytest.raises(NoRoute),
    ):
        ors.directions(CHICAGO, DALLAS)


@pytest.mark.parametrize("resp", [reply(bad_json=True), reply(body={"features": []}), reply(body=[1, 2]),
                                  reply(body=route_body(coords=([-87.63, 41.88],)))])
def test_malformed_responses(resp):
    with mock.patch.object(ors.requests, "request", return_value=resp), pytest.raises(OrsError):
        ors.directions(CHICAGO, DALLAS)


def test_geocoding_without_a_key_is_a_config_error():
    with (
        override_settings(ORS_API_KEY=""), mock.patch.object(ors.requests, "request") as call,
        pytest.raises(OrsConfigError),
    ):
        ors.geocode("1600 Pennsylvania Ave, Washington, DC")
    call.assert_not_called()


def osrm_body(coords=([-87.63, 41.88], [-96.80, 32.78]), meters=1_600_000.0):
    return {"code": "Ok", "routes": [{"geometry": {"type": "LineString", "coordinates": list(coords)},
                                      "distance": meters}]}


def test_without_a_key_routing_uses_the_osrm_demo_server_only():
    with override_settings(ORS_API_KEY=""),             mock.patch.object(ors.requests, "request", return_value=reply(body=osrm_body())) as call:
        route = ors.directions(CHICAGO, DALLAS)
    assert call.call_count == 1
    method, url = call.call_args.args
    assert (method, url) == ("GET", "https://router.project-osrm.org/route/v1/driving/-87.63,41.88;-96.8,32.78")
    assert "Authorization" not in call.call_args.kwargs["headers"]  # the ORS key never goes to OSRM
    assert route.provider == "osrm-demo"
    assert route.distance_miles == pytest.approx(994.2, abs=0.1)


@pytest.mark.parametrize("ors_failure", [requests.Timeout(), reply(500, {}), reply(503, {"error": "down"})])
def test_ors_timeout_or_5xx_falls_back_to_osrm(ors_failure):
    effects = [ors_failure, reply(body=osrm_body())]
    with mock.patch.object(ors.requests, "request", side_effect=effects) as call:
        route = ors.directions(CHICAGO, DALLAS)
    assert call.call_count == 2 and route.provider == "osrm-demo"


@pytest.mark.parametrize("ors_failure, raised", [(reply(403, {"error": "Access denied"}), OrsError),
                                                 (reply(429, {"error": "quota"}), OrsError),
                                                 (reply(404, {"error": {"code": 2009}}), NoRoute)])
def test_other_ors_failures_do_not_fall_back(ors_failure, raised):
    with mock.patch.object(ors.requests, "request", return_value=ors_failure) as call, pytest.raises(raised):
        ors.directions(CHICAGO, DALLAS)
    assert call.call_count == 1


def test_no_fallback_when_the_request_has_used_its_three_calls():
    token = ors.CALLS.set(["Geocoding", "Geocoding"])  # two free-text places already geocoded
    try:
        with mock.patch.object(ors.requests, "request", side_effect=requests.Timeout()) as call,                 pytest.raises(OrsTimeout):
            ors.directions(CHICAGO, DALLAS)
        assert call.call_count == 1 and ors.CALLS.get() == ["Geocoding", "Geocoding", "Directions"]
    finally:
        ors.CALLS.reset(token)


@pytest.mark.parametrize("osrm, raised", [(reply(400, {"code": "NoRoute", "message": "Impossible route"}), NoRoute),
                                          (reply(500, {}), OrsError), (reply(body={"code": "TooBig"}), OrsError)])
def test_osrm_failures(osrm, raised):
    with override_settings(ORS_API_KEY=""), mock.patch.object(ors.requests, "request", return_value=osrm),             pytest.raises(raised):
        ors.directions(CHICAGO, DALLAS)


def test_a_fallback_route_is_cached_briefly():
    with override_settings(ORS_API_KEY=""),             mock.patch.object(ors.requests, "request", return_value=reply(body=osrm_body())),             mock.patch.object(ors.cache, "set") as cache_set:
        ors.directions(CHICAGO, DALLAS)
    assert cache_set.call_args.args[2] == ors.FALLBACK_CACHE_SECONDS


def test_geocode_restricts_to_the_usa():
    body = {"features": [{"geometry": {"coordinates": [-77.03, 38.89]}}]}
    with mock.patch.object(ors.requests, "request", return_value=reply(body=body)) as call:
        place = ors.geocode("1600 Pennsylvania Ave, Washington, DC")
    assert call.call_args.args == ("GET", "https://api.heigit.org/pelias/v1/search")
    assert call.call_args.kwargs["params"]["boundary.country"] == "USA"
    assert (place.lat, place.lng) == (38.89, -77.03)


def test_geocode_not_found():
    with (
        mock.patch.object(ors.requests, "request", return_value=reply(body={"features": []})),
        pytest.raises(LocationNotFound),
    ):
        ors.geocode("Atlantis")


def test_geocode_rejects_a_partial_fallback_match():
    # With the USA filter, "Toronto, Canada" comes back as Toronto, OH, marked "fallback": not what was asked for.
    body = {"features": [{"geometry": {"coordinates": [-80.6, 40.46]},
                          "properties": {"label": "Toronto, OH, USA", "match_type": "fallback", "region_a": "OH"}}]}
    with mock.patch.object(ors.requests, "request", return_value=reply(body=body)), pytest.raises(LocationNotFound):
        ors.geocode("Toronto, Canada")


def test_a_repeated_route_is_served_from_the_cache():
    with mock.patch.object(ors.requests, "request", return_value=reply(body=route_body())) as call:
        first = ors.directions(CHICAGO, DALLAS)
        second = ors.directions(Location("Chicago", 41.880001, -87.630001), DALLAS)  # same to 4 decimals
    assert call.call_count == 1
    assert second == first


def test_a_different_route_is_not_served_from_the_cache():
    with mock.patch.object(ors.requests, "request", return_value=reply(body=route_body())) as call:
        ors.directions(CHICAGO, DALLAS)
        ors.directions(DALLAS, CHICAGO)
    assert call.call_count == 2


def test_failures_are_not_cached():
    with mock.patch.object(ors.requests, "request", side_effect=[reply(403, {}), reply(body=route_body())]) as call:
        with pytest.raises(OrsError):
            ors.directions(CHICAGO, DALLAS)
        ors.directions(CHICAGO, DALLAS)  # the failure was not cached, so this calls again
    assert call.call_count == 2


def test_a_repeated_geocode_is_served_from_the_cache():
    body = {"features": [{"geometry": {"coordinates": [-77.03, 38.89]}}]}
    with mock.patch.object(ors.requests, "request", return_value=reply(body=body)) as call:
        ors.geocode("1600 Pennsylvania Ave, Washington, DC")
        again = ors.geocode("1600  pennsylvania ave, washington, dc")
    assert call.call_count == 1
    assert (again.lat, again.lng) == (38.89, -77.03)
