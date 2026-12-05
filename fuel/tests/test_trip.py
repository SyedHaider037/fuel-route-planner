"""plan_trip with real local lookup, a mocked ORS route and a small synthetic stop index."""

from unittest import mock

import pytest
from django.test import override_settings

from fuel import ors, trip
from fuel.planner import NoFuelInRange
from fuel.stops import StopIndex

# A made-up straight route along 35 N from 100 W to 90 W: about 566 miles by the line, 600 by the "router".
ROUTE = {"features": [{"geometry": {"coordinates": [[-100.0, 35.0], [-90.0, 35.0]]},
                       "properties": {"summary": {"distance": 600 * ors.METERS_PER_MILE}}}]}
STOPS = StopIndex([
    {"id": 1, "name": "DEAR", "address": "I-40, EXIT 1", "city": "A", "state": "OK", "price": 4.0, "lat": 35.0, "lng": -98.0},
    {"id": 2, "name": "CHEAP", "address": "I-40, EXIT 2", "city": "B", "state": "AR", "price": 3.0, "lat": 35.0, "lng": -96.0},
    {"id": 3, "name": "FAR OFF", "address": "x", "city": "C", "state": "AR", "price": 1.5, "lat": 36.0, "lng": -95.0},
])


def ok(body):
    resp = mock.Mock(status_code=200)
    resp.json.return_value = body
    return resp


@pytest.fixture
def mocked():
    with override_settings(ORS_API_KEY="test-key"), \
            mock.patch.object(ors.requests, "request", return_value=ok(ROUTE)) as call, \
            mock.patch.object(trip, "get_stop_index", return_value=STOPS):
        yield call


def test_plans_a_trip_with_one_ors_call(mocked):
    body = trip.plan_trip("Amarillo, TX", "Memphis, TN")
    assert mocked.call_count == 1  # "City, ST" input: both places resolved locally, only the route call
    assert body["start"]["query"] == "Amarillo, TX"
    assert body["route"]["distance_miles"] == 600.0
    assert body["route"]["geometry"]["type"] == "LineString"
    # Start full (500 miles free). Cheapest in reach is CHEAP at mile 240, reached with 260 miles left; the
    # finish is 360 miles on, so buy 100 miles = 10 gal x 3.00. FAR OFF is outside the corridor; DEAR is skipped.
    [stop] = body["fuel_stops"]
    assert (stop["id"], stop["name"], stop["price_per_gallon"]) == (2, "CHEAP", 3.0)
    assert stop["mile"] == pytest.approx(240, abs=1)
    assert stop["gallons"] == pytest.approx(10.0, abs=0.01)
    assert stop["cost"] == 30.0
    # Amarillo has no stop within 25 miles and no TX stop here, so the 50-gallon starting tank is priced at the
    # average of all stops: (4 + 3 + 1.5) / 3 = 2.8333 -> 141.67.
    tank = body["start_tank"]
    assert (tank["gallons"], tank["price_per_gallon"], tank["cost"]) == (50.0, 2.833, 141.67)
    assert tank["priced_at"] == {"basis": "average price of all stops", "stop": None}
    assert body["summary"]["total_fuel_cost"] == 171.67
    assert body["assumptions"] == {"range_miles": 500, "mpg": 10, "start_price_radius_miles": 25}


def test_total_gallons_always_equal_distance_over_mpg(mocked):
    body = trip.plan_trip("Amarillo, TX", "Memphis, TN")
    assert body["summary"]["total_gallons"] == pytest.approx(600 / 10, abs=0.01)


def test_a_trip_within_range_still_pays_for_its_fuel(mocked):
    short = {"features": [{"geometry": {"coordinates": [[-100.0, 35.0], [-98.0, 35.0]]},
                           "properties": {"summary": {"distance": 120 * ors.METERS_PER_MILE}}}]}
    mocked.return_value = ok(short)
    body = trip.plan_trip("Amarillo, TX", "Memphis, TN")
    assert body["fuel_stops"] == []
    assert body["start_tank"]["gallons"] == body["summary"]["total_gallons"] == 12.0
    assert body["summary"]["total_fuel_cost"] == body["start_tank"]["cost"] > 0


def test_same_place_is_refused_before_any_call(mocked):
    with pytest.raises(trip.SamePlace):
        trip.plan_trip("Chicago, IL", " chicago ,il ")
    mocked.assert_not_called()


def test_a_gap_beyond_the_range_propagates(mocked):
    with override_settings(FUEL_RANGE_MILES=200), pytest.raises(NoFuelInRange):
        trip.plan_trip("Amarillo, TX", "Memphis, TN")


def test_start_price_prefers_the_cheapest_stop_near_the_start():
    index = StopIndex([
        {"id": 1, "name": "NEAR DEAR", "city": "A", "state": "OK", "price": 4.0, "lat": 35.0, "lng": -98.0},
        {"id": 2, "name": "NEAR CHEAP", "city": "B", "state": "OK", "price": 3.5, "lat": 35.2, "lng": -98.0},
        {"id": 3, "name": "FAR CHEAPEST", "city": "C", "state": "OK", "price": 2.0, "lat": 36.0, "lng": -98.0},
    ])
    price, how = index.start_price(35.0, -98.0, "OK")
    assert price == 3.5 and how["stop"]["id"] == 2 and how["stop"]["miles_from_start"] == pytest.approx(13.8, abs=0.1)


def test_start_price_falls_back_to_the_state_then_the_overall_average():
    index = StopIndex([
        {"id": 1, "name": "X", "city": "A", "state": "OK", "price": 3.0, "lat": 35.0, "lng": -98.0},
        {"id": 2, "name": "Y", "city": "B", "state": "OK", "price": 4.0, "lat": 36.0, "lng": -97.0},
        {"id": 3, "name": "Z", "city": "C", "state": "TX", "price": 5.0, "lat": 32.0, "lng": -97.0},
    ])
    price, how = index.start_price(34.0, -100.0, "ok")
    assert price == 3.5 and how["basis"].startswith("average price in OK")
    price, how = index.start_price(34.0, -100.0, None)
    assert price == pytest.approx(4.0) and how["basis"] == "average price of all stops"


def test_meta_counts_the_real_map_api_calls(mocked):
    first = trip.plan_trip("Amarillo, TX", "Memphis, TN")
    again = trip.plan_trip("Amarillo, TX", "Memphis, TN")
    assert (first["meta"]["ors_calls"], first["meta"]["cached"]) == (1, False)
    assert (again["meta"]["ors_calls"], again["meta"]["cached"]) == (0, True)
    assert mocked.call_count == 1
    assert first["meta"]["server_ms"] >= 0


def test_stops_show_their_distance_from_the_route(mocked):
    [stop] = trip.plan_trip("Amarillo, TX", "Memphis, TN")["fuel_stops"]
    assert stop["distance_from_route_miles"] == pytest.approx(0, abs=0.1)  # CHEAP sits on the line


def test_detour_is_shown_but_not_added_to_the_totals(mocked):
    off_route = StopIndex([{**STOPS.stops[1], "lat": 35.1}])  # CHEAP moved about 6.9 miles north of the line
    with mock.patch.object(trip, "get_stop_index", return_value=off_route):
        body = trip.plan_trip("Amarillo, TX", "Memphis, TN")
    [stop] = body["fuel_stops"]
    assert stop["distance_from_route_miles"] == pytest.approx(6.9, abs=0.1)
    assert stop["detour_miles"] == pytest.approx(2 * stop["distance_from_route_miles"], abs=0.1)
    assert stop["detour_cost"] == pytest.approx(stop["detour_miles"] / 10 * 3.0, abs=0.02)
    assert body["summary"]["total_fuel_cost"] == round(body["start_tank"]["cost"] + stop["cost"], 2)


def test_without_a_key_a_city_state_trip_is_routed_by_the_osrm_fallback(mocked):
    osrm = {"code": "Ok", "routes": [{"geometry": ROUTE["features"][0]["geometry"], "distance": 600 * ors.METERS_PER_MILE}]}
    mocked.return_value = ok(osrm)
    with override_settings(ORS_API_KEY=""):
        body = trip.plan_trip("Amarillo, TX", "Memphis, TN")
    assert body["meta"]["route_provider"] == "osrm-demo" and body["meta"]["ors_calls"] == 1
    assert body["summary"]["fuel_stop_count"] == 1


def test_the_provider_is_openrouteservice_normally(mocked):
    assert trip.plan_trip("Amarillo, TX", "Memphis, TN")["meta"]["route_provider"] == "openrouteservice"
