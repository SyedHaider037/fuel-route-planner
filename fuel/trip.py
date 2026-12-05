"""Joins the parts: resolve both places, one route call, stops along the route, the fuel plan, the response."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings

from . import ors
from .places import resolve
from .planner import CENT, plan_fuel
from .stops import START_PRICE_RADIUS_MILES, get_stop_index


class SamePlace(ValueError):
    pass


def _point(place: ors.Location) -> dict:
    return {"query": place.query, "lat": place.lat, "lng": place.lng}


def plan_trip(start_text: str, finish_text: str) -> dict:
    """The response body for POST /api/route/ (docs/REQUIREMENTS.md F4). Errors propagate as typed exceptions."""
    start, finish = resolve(start_text), resolve(finish_text)
    if (round(start.lat, 4), round(start.lng, 4)) == (round(finish.lat, 4), round(finish.lng, 4)):
        raise SamePlace("Start and finish are the same place.")

    route = ors.directions(start, finish)
    index = get_stop_index()
    stops = index.along_route(route.coordinates, settings.STOP_CORRIDOR_MILES, route.distance_miles)
    plan = plan_fuel(stops, route.distance_miles, range_miles=settings.FUEL_RANGE_MILES, mpg=settings.FUEL_MPG)

    # The truck starts full and arrives empty, so it burns the whole starting tank, or the whole trip's fuel if
    # the trip is shorter than the range. That fuel is priced at the start (A1); purchases cover the rest.
    start_gallons = min(route.distance_miles, settings.FUEL_RANGE_MILES) / settings.FUEL_MPG
    start_price, priced_at = index.start_price(start.lat, start.lng, start.state)
    start_cost = (Decimal(str(start_gallons)) * Decimal(str(start_price))).quantize(CENT, rounding=ROUND_HALF_UP)

    return {
        "start": _point(start),
        "finish": _point(finish),
        "route": {
            "distance_miles": round(route.distance_miles, 1),
            "geometry": {"type": "LineString", "coordinates": route.coordinates},
        },
        "start_tank": {
            "gallons": round(start_gallons, 2),
            "price_per_gallon": round(start_price, 3),
            "cost": float(start_cost),
            "priced_at": priced_at,
        },
        "fuel_stops": [
            {
                "id": p.stop["id"],
                "name": p.stop["name"],
                "address": p.stop["address"],
                "city": p.stop["city"],
                "state": p.stop["state"],
                "lat": p.stop["lat"],
                "lng": p.stop["lng"],
                "mile": round(p.stop["mile"], 1),
                "price_per_gallon": round(p.stop["price"], 3),
                "gallons": round(p.gallons, 2),
                "cost": float(p.cost),
            }
            for p in plan.purchases
        ],
        "total_gallons": round(start_gallons + plan.total_gallons, 2),  # always distance / mpg
        "total_fuel_cost": float(start_cost + plan.total_cost),
        "assumptions": {
            "range_miles": settings.FUEL_RANGE_MILES,
            "mpg": settings.FUEL_MPG,
            "start_price_radius_miles": START_PRICE_RADIUS_MILES,
        },
    }
