"""Joins the parts: resolve both places, one route call, stops along the route, the fuel plan, the response."""

from __future__ import annotations

from django.conf import settings

from . import ors
from .places import resolve
from .planner import plan_fuel
from .stops import get_stop_index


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
    stops = get_stop_index().along_route(route.coordinates, settings.STOP_CORRIDOR_MILES, route.distance_miles)
    plan = plan_fuel(
        stops,
        route.distance_miles,
        range_miles=settings.FUEL_RANGE_MILES,
        mpg=settings.FUEL_MPG,
        start_tank_free=settings.START_TANK_FREE,
    )
    return {
        "start": _point(start),
        "finish": _point(finish),
        "route": {
            "distance_miles": round(route.distance_miles, 1),
            "geometry": {"type": "LineString", "coordinates": route.coordinates},
        },
        "fuel_stops": [
            {
                "id": p.stop["id"],
                "name": p.stop["name"],
                "address": p.stop.get("address"),
                "city": p.stop.get("city"),
                "state": p.stop.get("state"),
                "lat": p.stop.get("lat", start.lat),  # a paid start is bought at the start
                "lng": p.stop.get("lng", start.lng),
                "mile": round(p.stop["mile"], 1),
                "price_per_gallon": round(p.stop["price"], 3),
                "gallons": round(p.gallons, 2),
                "cost": float(p.cost),
            }
            for p in plan.purchases
        ],
        "total_gallons": round(plan.total_gallons, 2),
        "total_fuel_cost": float(plan.total_cost),
        "assumptions": {
            "range_miles": settings.FUEL_RANGE_MILES,
            "mpg": settings.FUEL_MPG,
            "start_tank_free": settings.START_TANK_FREE,
        },
    }
