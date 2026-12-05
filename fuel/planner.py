"""
Cheapest-fuel-ahead greedy planner for a fixed route (docs/ARCHITECTURE.md). Pure: no Django.

Fuel is counted in miles of range; gallons = miles / mpg.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from itertools import pairwise

CENT = Decimal("0.01")
EPSILON_MILES = 1e-9  # float slack: smaller purchases are noise


class NoFuelInRange(ValueError):
    """Some stretch of the route is longer than the range with no stop to refuel."""

    def __init__(self, mile: float, gap_miles: float, message: str | None = None):
        super().__init__(message or f"No fuel stop for {gap_miles:.0f} miles after mile {mile:.0f}.")
        self.mile = mile
        self.gap_miles = gap_miles


@dataclass(frozen=True)
class Purchase:
    stop: dict  # the stop as given (with "mile" and "price"), or a synthetic start entry
    gallons: float
    cost: Decimal  # gallons x price, rounded half-up to cents


@dataclass(frozen=True)
class FuelPlan:
    purchases: list[Purchase] = field(default_factory=list)

    @property
    def total_gallons(self) -> float:
        return sum(p.gallons for p in self.purchases)

    @property
    def total_cost(self) -> Decimal:
        return sum((p.cost for p in self.purchases), Decimal("0.00"))


def plan_fuel(stops: list[dict], distance_miles: float, *, range_miles: float, mpg: float) -> FuelPlan:
    """
    Cheapest purchases at `stops` (dicts with "mile" and "price") for driving `distance_miles`, starting with a
    full tank.

    The fuel already in the tank is a fixed cost (it is all burned, or the whole trip runs on it), so it does not
    change which purchases are cheapest; the caller prices it (see fuel/trip.py). Here it counts as free.

    At each node: if a cheaper node lies within range, buy just enough to reach the nearest one; otherwise fill
    up and go to the cheapest node within range. The finish counts as cheapest, so the truck arrives empty.
    Raises NoFuelInRange if any gap is longer than the range.
    """
    on_route = sorted((s for s in stops if 0 <= s["mile"] < distance_miles), key=lambda s: (s["mile"], s["price"]))
    start = {"id": None, "name": "Start (full tank)", "mile": 0.0, "price": 0.0}
    fuel = range_miles
    finish = {"id": None, "name": "Finish", "mile": distance_miles, "price": float("-inf")}
    nodes = [start, *on_route, finish]

    for here, there in pairwise(nodes):
        gap = there["mile"] - here["mile"]
        if gap > range_miles + EPSILON_MILES:
            raise NoFuelInRange(here["mile"], gap)

    purchases: list[Purchase] = []
    i = 0
    while i < len(nodes) - 1:
        here = nodes[i]
        reach = here["mile"] + range_miles + EPSILON_MILES
        ahead = range(i + 1, len(nodes))
        cheaper = next((j for j in ahead if nodes[j]["mile"] <= reach and nodes[j]["price"] < here["price"]), None)
        if cheaper is not None:
            target = cheaper
            buy = max(0.0, (nodes[target]["mile"] - here["mile"]) - fuel)
        else:
            in_reach = [j for j in ahead if nodes[j]["mile"] <= reach]
            target = min(in_reach, key=lambda j: (nodes[j]["price"], nodes[j]["mile"]))
            buy = range_miles - fuel
        if buy > EPSILON_MILES:  # never at the start: the tank is already full there
            gallons = buy / mpg
            cost = (Decimal(str(gallons)) * Decimal(str(here["price"]))).quantize(CENT, rounding=ROUND_HALF_UP)
            purchases.append(Purchase(stop=here, gallons=gallons, cost=cost))
        fuel += buy - (nodes[target]["mile"] - here["mile"])
        i = target
    return FuelPlan(purchases)
