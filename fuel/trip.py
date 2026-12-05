"""Joins the parts: resolve both places, one route call, stops along the route, the fuel plan, the response."""

from __future__ import annotations

import time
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
    began, token = time.perf_counter(), ors.CALLS.set([])
    try:
        return _plan(start_text, finish_text, began)
    finally:
        ors.CALLS.reset(token)


def _plan(start_text: str, finish_text: str, began: float) -> dict:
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

    total_gallons = round(start_gallons + plan.total_gallons, 2)  # always distance / mpg
    calls = len(ors.CALLS.get())
    return {
        "summary": {
            "distance_miles": round(route.distance_miles, 1),
            "total_gallons": total_gallons,
            "total_fuel_cost": float(start_cost + plan.total_cost),
            "fuel_stop_count": len(plan.purchases),
        },
        "start": _point(start),
        "finish": _point(finish),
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
                "distance_from_route_miles": round(p.stop["offset_miles"], 1),
                # Shown only, not planned on or added to the totals: a fixed cost per visit breaks the planner's
                # optimality (docs/REQUIREMENTS.md A7).
                "detour_miles": round(2 * p.stop["offset_miles"], 1),
                "detour_cost": float((Decimal(str(2 * p.stop["offset_miles"] / settings.FUEL_MPG))
                                      * Decimal(str(p.stop["price"]))).quantize(CENT, rounding=ROUND_HALF_UP)),
                "price_per_gallon": round(p.stop["price"], 3),
                "gallons": round(p.gallons, 2),
                "cost": float(p.cost),
            }
            for p in plan.purchases
        ],
        "assumptions": {
            "range_miles": settings.FUEL_RANGE_MILES,
            "mpg": settings.FUEL_MPG,
            "start_price_radius_miles": START_PRICE_RADIUS_MILES,
        },
        "meta": {
            "ors_calls": calls,
            "cached": calls == 0,  # everything came from the cache: no map-API call for this request
            "server_ms": round((time.perf_counter() - began) * 1000),
            "route_provider": route.provider,  # "openrouteservice", or "osrm-demo" for the keyless fallback
        },
        "route": {  # last: by far the largest part
            "distance_miles": round(route.distance_miles, 1),
            "geometry": {"type": "LineString", "coordinates": route.coordinates},
        },
    }
