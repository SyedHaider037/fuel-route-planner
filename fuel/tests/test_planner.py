"""Fuel planner: hand-calculated cases, invariants, and a brute-force check that greedy is optimal (T4)."""

import random
from decimal import Decimal
from functools import lru_cache

import pytest

from fuel.planner import NoFuelInRange, plan_fuel


def s(id_, mile, price):
    return {"id": id_, "name": f"S{id_}", "mile": mile, "price": price}


def plan(stops, distance, free=True, range_miles=500, mpg=10):
    return plan_fuel(stops, distance, range_miles=range_miles, mpg=mpg, start_tank_free=free)


def bought(result):
    return [(p.stop["id"], round(p.gallons, 6), p.cost) for p in result.purchases]


def test_trip_within_range_buys_nothing():
    result = plan([s(1, 100, 3.0)], 300)
    assert result.purchases == []
    assert result.total_cost == Decimal("0.00")
    assert result.total_gallons == 0


def test_fills_up_and_goes_to_cheapest_in_reach():
    # Start full. Cheapest in reach is B (3.00 at 450, A at 200 is 4.00), arriving with 50 miles left.
    # From B the finish is in reach: buy 400 miles = 40 gal x 3.00.
    result = plan([s("A", 200, 4.0), s("B", 450, 3.0)], 900)
    assert bought(result) == [("B", 40.0, Decimal("120.00"))]


def test_buys_just_enough_to_reach_a_cheaper_stop():
    # At A (4.00, 200 miles left) B (3.00) is 300 miles on: buy 100 miles. At B buy the last 400 miles.
    result = plan([s("A", 300, 4.0), s("B", 600, 3.0)], 1000)
    assert bought(result) == [("A", 10.0, Decimal("40.00")), ("B", 40.0, Decimal("120.00"))]
    assert result.total_cost == Decimal("160.00")


def test_fills_up_when_nothing_cheaper_is_in_reach():
    # At A (3.00) the next stop B costs more: fill up (400 miles), then buy only what B must add.
    result = plan([s("A", 400, 3.0), s("B", 800, 3.5)], 1200)
    assert bought(result) == [("A", 40.0, Decimal("120.00")), ("B", 30.0, Decimal("105.00"))]
    assert result.total_cost == Decimal("225.00")
    assert result.total_gallons == pytest.approx(70.0)


@pytest.mark.parametrize("stops, distance, gap_mile", [
    ([s(1, 100, 3.0), s(2, 700, 3.0)], 1000, 100),   # between two stops
    ([s(1, 600, 3.0)], 900, 0),                      # start to the first stop
    ([s(1, 300, 3.0)], 900, 300),                    # last stop to the finish
])
def test_gap_longer_than_range_fails(stops, distance, gap_mile):
    with pytest.raises(NoFuelInRange) as err:
        plan(stops, distance)
    assert err.value.mile == gap_mile


def test_paid_start_buys_at_the_start_at_the_first_stop_price():
    result = plan([s("A", 100, 3.2)], 300, free=False)
    assert bought(result) == [(None, 30.0, Decimal("96.00"))]
    assert result.purchases[0].stop["mile"] == 0


def test_paid_start_needs_a_stop_to_price_the_fuel():
    with pytest.raises(NoFuelInRange):
        plan([], 300, free=False)


def test_stops_off_the_ends_of_the_route_are_ignored():
    result = plan([s("past", 950, 1.0), s("B", 450, 3.0)], 900)
    assert [p.stop["id"] for p in result.purchases] == ["B"]


@pytest.mark.parametrize("price, cost", [(3.002, "3.75"), (3.006, "3.76"), (3.012, "3.77")])
def test_cost_is_rounded_half_up_to_cents(price, cost):
    # Paid start, 12.5 miles at 10 mpg: the start buys 1.25 gal. 1.25 x 3.012 = 3.765 exactly: half-up gives
    # 3.77 (banker's rounding would give 3.76).
    result = plan([s("A", 5, price)], 12.5, free=False)
    assert result.purchases[0].gallons == 1.25
    assert result.purchases[0].cost == Decimal(cost)


def simulate(result, stops, distance, range_miles, start_fuel):
    """Drive the plan; return fuel levels on arrival at and departure from every stop."""
    buys = {p.stop["mile"]: p.gallons * 10 for p in result.purchases}  # mpg 10, keyed by mile
    fuel, mile, levels = start_fuel + buys.pop(0, 0.0), 0.0, []
    for stop in sorted(stops, key=lambda x: x["mile"]) + [{"mile": distance}]:
        fuel -= stop["mile"] - mile
        levels.append(fuel)
        fuel += buys.get(stop["mile"], 0.0) if stop["mile"] < distance else 0.0
        levels.append(fuel)
        mile = stop["mile"]
    return levels


@pytest.mark.parametrize("seed", range(5))
def test_invariants_on_random_routes(seed):
    rng = random.Random(seed)
    distance = rng.uniform(600, 3000)
    stops = [s(i, rng.uniform(0, distance), rng.uniform(2.7, 4.5)) for i in range(int(distance / 40))]
    for free in (True, False):
        result = plan(stops, distance, free=free)
        levels = simulate(result, stops, distance, 500, 500 if free else 0)
        assert all(-1e-6 <= level <= 500 + 1e-6 for level in levels)
        assert levels[-2] == pytest.approx(0, abs=1e-6)  # arrives empty
        free_miles = 500 if free else 0
        assert result.total_gallons == pytest.approx((distance - free_miles) / 10)
        assert result.total_cost == sum(p.cost for p in result.purchases)


def brute_force_cost(stops, distance, range_miles, start_fuel, start_price):
    """Exact optimum by trying every whole-mile purchase at every node (mpg 1, integer data)."""
    nodes = [(0, start_price)] + sorted((x["mile"], x["price"]) for x in stops) + [(distance, 0)]

    @lru_cache(maxsize=None)
    def best(i, fuel):
        if i == len(nodes) - 1:
            return 0
        mile, price = nodes[i]
        gap = nodes[i + 1][0] - mile
        options = [buy * price + best(i + 1, fuel + buy - gap)
                   for buy in range(max(0, gap - fuel), range_miles - fuel + 1)]
        return min(options, default=float("inf"))

    return best(0, start_fuel)


@pytest.mark.parametrize("seed", range(200))
def test_greedy_matches_brute_force_optimum(seed):
    rng = random.Random(seed)
    range_miles, distance = 10, rng.randint(11, 40)
    stops = [s(i, m, rng.randint(1, 9)) for i, m in enumerate(sorted(rng.sample(range(1, distance), rng.randint(1, 8))))]
    free = seed % 2 == 0
    try:
        result = plan_fuel(stops, distance, range_miles=range_miles, mpg=1, start_tank_free=free)
    except NoFuelInRange:
        assert brute_force_cost(stops, distance, range_miles, range_miles if free else 0,
                                0 if free else stops[0]["price"]) == float("inf")
        return
    greedy = sum(p.gallons * p.stop["price"] for p in result.purchases)
    optimum = brute_force_cost(stops, distance, range_miles, range_miles if free else 0, 0 if free else stops[0]["price"])
    assert greedy == pytest.approx(optimum)
