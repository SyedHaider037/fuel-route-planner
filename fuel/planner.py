"""
Cheapest-fuel-ahead greedy planner for a fixed route (docs/ARCHITECTURE.md). Pure: no Django.

Fuel is counted in miles of range; gallons = miles / mpg.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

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


def plan_fuel(
    stops: list[dict], distance_miles: float, *, range_miles: float, mpg: float, start_tank_free: bool
) -> FuelPlan:
    """
    Cheapest purchases for driving `distance_miles` past `stops` (dicts with "mile" and "price").

    At each node: if a cheaper node lies within range, buy just enough to reach the nearest one; otherwise fill
    up and go to the cheapest node within range. The finish counts as cheapest, so the truck arrives empty.
    With start_tank_free the truck starts full at no cost; otherwise it starts empty and buys at the start,
    priced at the first stop on the route. Raises NoFuelInRange if any gap is longer than the range.
    """
    on_route = sorted((s for s in stops if 0 <= s["mile"] < distance_miles), key=lambda s: (s["mile"], s["price"]))
    if start_tank_free:
        start = {"id": None, "name": "Start (full tank, not charged)", "mile": 0.0, "price": 0.0}
        fuel = range_miles
    else:
        if not on_route:
            raise NoFuelInRange(0.0, distance_miles, "No fuel stop on the route to price the starting fuel.")
        start = {"id": None, "name": "Start (priced at the first stop)", "mile": 0.0, "price": on_route[0]["price"]}
        fuel = 0.0
    finish = {"id": None, "name": "Finish", "mile": distance_miles, "price": float("-inf")}
    nodes = [start, *on_route, finish]

    for here, there in zip(nodes, nodes[1:]):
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
        if buy > EPSILON_MILES:  # never at a free start: the tank is already full there
            gallons = buy / mpg
            cost = (Decimal(str(gallons)) * Decimal(str(here["price"]))).quantize(CENT, rounding=ROUND_HALF_UP)
            purchases.append(Purchase(stop=here, gallons=gallons, cost=cost))
        fuel += buy - (nodes[target]["mile"] - here["mile"])
        i = target
    return FuelPlan(purchases)
