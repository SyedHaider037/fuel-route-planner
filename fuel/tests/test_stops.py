import numpy as np
import pytest

from fuel.stops import MILES_PER_DEGREE, StopIndex, get_stop_index, haversine_miles

LAT = 35.0
MILES_PER_LNG_DEGREE = MILES_PER_DEGREE * np.cos(np.radians(LAT))  # about 56.6 at 35 degrees north


def stop(id_, lat, lng, price=3.0):
    return {"id": id_, "name": f"S{id_}", "price": price, "lat": lat, "lng": lng}


def north(miles):
    return LAT + miles / MILES_PER_DEGREE


# East-west route along 35 N from 100 W to 95 W, about 283 miles.
STRAIGHT = [[-100.0, LAT], [-95.0, LAT]]
STOPS = [
    stop(1, LAT, -99.0),            # on the line, about 56.6 miles in
    stop(2, north(5), -97.0),       # 5 miles off the line: inside a 10-mile corridor
    stop(3, north(15), -96.0),      # 15 miles off: outside
    stop(4, LAT, -94.0),            # past the finish by about 57 miles: outside
    stop(5, LAT, -100.1),           # 5.7 miles before the start: inside, at mile 0
    stop(6, north(-3), -95.1),      # just before the finish, south of the line
]


def ids(found):
    return [s["id"] for s in found]


def test_corridor_filter_and_order():
    found = StopIndex(STOPS).along_route(STRAIGHT, corridor_miles=10)
    assert ids(found) == [5, 1, 2, 6]


def test_mile_markers_and_offsets():
    found = {s["id"]: s for s in StopIndex(STOPS).along_route(STRAIGHT, corridor_miles=10)}
    assert found[5]["mile"] == pytest.approx(0, abs=0.01)
    assert found[1]["mile"] == pytest.approx(MILES_PER_LNG_DEGREE, rel=0.01)
    assert found[2]["mile"] == pytest.approx(3 * MILES_PER_LNG_DEGREE, rel=0.01)
    assert found[6]["mile"] == pytest.approx(4.9 * MILES_PER_LNG_DEGREE, rel=0.01)
    assert found[2]["offset_miles"] == pytest.approx(5, abs=0.1)
    assert found[6]["offset_miles"] == pytest.approx(3, abs=0.1)


def test_one_long_segment_and_many_short_ones_agree():
    # 400 vertices: several chunks. Nearest-segment math must give the same answer as one long segment.
    dense = [[lng, LAT] for lng in np.linspace(-100, -95, 400)]
    sparse = StopIndex(STOPS).along_route(STRAIGHT, corridor_miles=10)
    many = StopIndex(STOPS).along_route(dense, corridor_miles=10)
    assert ids(many) == ids(sparse)
    for a, b in zip(sparse, many):
        assert a["mile"] == pytest.approx(b["mile"], abs=0.5)


def test_mile_follows_the_route_around_a_corner():
    # East one degree, then north one degree. The stop sits beside the northbound leg.
    route = [[-100.0, LAT], [-99.0, LAT], [-99.0, LAT + 1]]
    found = StopIndex([stop(1, LAT + 0.5, -98.95)]).along_route(route, corridor_miles=10)
    leg1 = haversine_miles(LAT, -100.0, LAT, -99.0)
    assert found[0]["mile"] == pytest.approx(leg1 + 0.5 * MILES_PER_DEGREE, rel=0.01)
    assert found[0]["offset_miles"] == pytest.approx(0.05 * MILES_PER_LNG_DEGREE, abs=0.1)


def test_mile_markers_scale_to_the_router_distance():
    index = StopIndex(STOPS)
    plain = {s["id"]: s["mile"] for s in index.along_route(STRAIGHT, corridor_miles=10)}
    route_miles = haversine_miles(LAT, -100.0, LAT, -95.0)
    scaled = {s["id"]: s["mile"] for s in index.along_route(STRAIGHT, corridor_miles=10, total_miles=route_miles * 1.1)}
    assert scaled[1] == pytest.approx(plain[1] * 1.1)


def test_only_the_cheapest_stop_per_town_is_kept():
    index = StopIndex([stop(1, LAT, -98.0, 3.50), stop(2, LAT, -98.0, 3.10), stop(3, LAT, -98.0, 3.10)])
    found = index.along_route(STRAIGHT, corridor_miles=10)
    assert [(s["id"], s["price"]) for s in found] == [(2, 3.10)]  # the tie goes to the lower id


def test_degenerate_routes():
    index = StopIndex(STOPS)
    assert index.along_route([], corridor_miles=10) == []
    assert index.along_route([[-99.0, LAT]], corridor_miles=10) == []
    found = index.along_route([[-99.0, LAT], [-99.0, LAT]], corridor_miles=10)  # zero-length segment
    assert ids(found) == [1]


def test_loads_the_committed_stops_once():
    index = get_stop_index()
    assert index is get_stop_index()
    assert len(index.stops) == 6220
    first = index.stops[0]
    assert set(first) == {"id", "name", "address", "city", "state", "price", "lat", "lng"}
    assert isinstance(first["id"], int) and isinstance(first["price"], float)
