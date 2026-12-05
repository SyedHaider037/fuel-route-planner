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
    assert stop["cost"] == body["total_fuel_cost"] == 30.0
    assert body["assumptions"] == {"range_miles": 500, "mpg": 10, "start_tank_free": True}


def test_total_gallons_cover_the_distance_beyond_the_free_tank(mocked):
    body = trip.plan_trip("Amarillo, TX", "Memphis, TN")
    assert body["total_gallons"] == pytest.approx((600 - 500) / 10, abs=0.01)


def test_paid_start_is_listed_at_the_start(mocked):
    with override_settings(START_TANK_FREE=False):
        body = trip.plan_trip("Amarillo, TX", "Memphis, TN")
    first = body["fuel_stops"][0]
    assert first["id"] is None and first["mile"] == 0
    assert (first["lat"], first["lng"]) == (body["start"]["lat"], body["start"]["lng"])
    assert body["total_gallons"] == pytest.approx(60.0, abs=0.01)


def test_same_place_is_refused_before_any_call(mocked):
    with pytest.raises(trip.SamePlace):
        trip.plan_trip("Chicago, IL", " chicago ,il ")
    mocked.assert_not_called()


def test_a_gap_beyond_the_range_propagates(mocked):
    with override_settings(FUEL_RANGE_MILES=200), pytest.raises(NoFuelInRange):
        trip.plan_trip("Amarillo, TX", "Memphis, TN")
