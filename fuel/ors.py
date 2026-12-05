"""
OpenRouteService (api.heigit.org) client, plus a keyless routing fallback to the public OSRM demo server.
The old api.openrouteservice.org host is shut down.
"""

from __future__ import annotations

import hashlib
from contextvars import ContextVar
from dataclasses import dataclass

import requests
from django.conf import settings
from django.core.cache import cache

ORS_API_BASE = "https://api.heigit.org"
GEOCODE_URL = f"{ORS_API_BASE}/pelias/v1/search"
DIRECTIONS_URL = f"{ORS_API_BASE}/openrouteservice/v2/directions/driving-hgv/geojson"

METERS_PER_MILE = 1609.344
# ORS error codes that mean "no route for these points" rather than a service failure: 2004 the route is longer
# than the 6,000 km limit, 2009 no route found, 2010 a point is too far from any road.
NO_ROUTE_CODES = {2004, 2009, 2010}
CACHE_SECONDS = 24 * 60 * 60  # successful answers only; failures are never cached

# Fallback for routing only, used when there is no ORS key or ORS times out or fails with a 5xx. It is the public
# OSRM demo server: a car profile, no uptime promise, fair use only (about 1 request a second). Not for production.
OSRM_ROUTE_URL = "https://router.project-osrm.org/route/v1/driving"
OSRM_NO_ROUTE_CODES = {"NoRoute", "NoSegment"}
FALLBACK_CACHE_SECONDS = 10 * 60  # short, so a brief ORS outage does not pin a car route for a day
MAX_CALLS_PER_REQUEST = 3
PROVIDER_ORS, PROVIDER_OSRM = "openrouteservice", "osrm-demo"


class OrsError(RuntimeError):
    """The service failed or answered with something unusable."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class OrsConfigError(OrsError):
    """Our side is misconfigured (no API key)."""


class OrsTimeout(OrsError):
    pass


class NoRoute(OrsError):
    """ORS answered, but there is no truck route between the points."""


class LocationNotFound(OrsError):
    pass


@dataclass(frozen=True)
class Route:
    coordinates: list[list[float]]  # GeoJSON [lng, lat] pairs
    distance_miles: float
    provider: str = PROVIDER_ORS


@dataclass(frozen=True)
class Location:
    query: str
    lat: float
    lng: float
    state: str | None = None  # two-letter code when known


def _api_key() -> str:
    if not settings.ORS_API_KEY:
        raise OrsConfigError("ORS_API_KEY is not set.")
    return settings.ORS_API_KEY


# Map-API calls made in the current request, when a caller is counting (fuel/trip.py sets a fresh list).
CALLS: ContextVar[list | None] = ContextVar("ors_calls", default=None)


def _send(method: str, url: str, what: str, *, auth: bool = True, **kwargs) -> dict:
    """One HTTP call; returns the JSON body. The ORS key is only ever in the Authorization header."""
    headers = {"Authorization": _api_key()} if auth else {}
    if (calls := CALLS.get()) is not None:
        calls.append(what)
    try:
        resp = requests.request(method, url, headers=headers, timeout=settings.ORS_TIMEOUT_SECONDS, **kwargs)
    except requests.Timeout as exc:
        raise OrsTimeout(f"{what} timed out.") from exc
    except requests.RequestException as exc:
        raise OrsError(f"{what} request failed: {exc.__class__.__name__}.") from exc
    try:
        body = resp.json()
    except ValueError:
        body = None
    if resp.status_code != 200:
        error = body.get("error") if isinstance(body, dict) else None  # a dict with a code, or plain text
        code = error.get("code") if isinstance(error, dict) else None
        if url == DIRECTIONS_URL and (resp.status_code == 404 or code in NO_ROUTE_CODES):
            raise NoRoute("No truck route between these locations.", status=resp.status_code)
        if url.startswith(OSRM_ROUTE_URL) and isinstance(body, dict) and body.get("code") in OSRM_NO_ROUTE_CODES:
            raise NoRoute("No route between these locations.", status=resp.status_code)
        raise OrsError(f"{what} returned HTTP {resp.status_code}.", status=resp.status_code)
    if not isinstance(body, dict):
        raise OrsError(f"{what} returned invalid JSON.")
    return body


def geocode_search(text: str, **params) -> list[dict]:
    """Pelias search; returns the GeoJSON features (possibly empty). Raises OrsError on any failure."""
    return _send("GET", GEOCODE_URL, "Geocoding", params={"text": text, **params}).get("features") or []


def _cache_key(kind: str, value: str) -> str:
    return f"ors:{kind}:" + hashlib.sha256(value.encode()).hexdigest()


def geocode(text: str) -> Location:
    """Free text to a point in the USA (one call, or none if cached)."""
    key = _cache_key("geocode", " ".join(text.lower().split()))
    point = cache.get(key)
    if point is None:
        features = geocode_search(text, **{"boundary.country": "USA", "size": 1})
        coords = ((features[0].get("geometry") or {}).get("coordinates") or []) if features else []
        props = (features[0].get("properties") or {}) if features else {}
        # "fallback": Pelias matched only part of the text, e.g. "Toronto, Canada" -> Toronto, OH. Not the place asked for.
        if len(coords) != 2 or props.get("match_type") == "fallback":
            raise LocationNotFound(f"Could not find {text!r} in the USA.")
        state = (props.get("region_a") or "").upper() or None
        point = (float(coords[1]), float(coords[0]), state)
        cache.set(key, point, CACHE_SECONDS)
    return Location(query=text, lat=point[0], lng=point[1], state=point[2])


def directions(start: Location, finish: Location) -> Route:
    """
    The route line as GeoJSON coordinates and its miles (no call if cached): one ORS driving-hgv call, or the OSRM
    demo server when there is no ORS key or ORS times out or fails with a 5xx, if the request has a call to spare.
    """
    key = _cache_key("route", f"{start.lng:.4f},{start.lat:.4f};{finish.lng:.4f},{finish.lat:.4f}")
    route = cache.get(key)
    if route is None:
        try:
            route = _fetch_route(start, finish)
        except OrsError as exc:
            calls = CALLS.get()
            ors_down = isinstance(exc, (OrsConfigError, OrsTimeout)) or (exc.status or 0) >= 500
            if not ors_down or (calls is not None and len(calls) >= MAX_CALLS_PER_REQUEST):
                raise
            route = _fetch_osrm_route(start, finish)
        cache.set(key, route, CACHE_SECONDS if route.provider == PROVIDER_ORS else FALLBACK_CACHE_SECONDS)
    return route


def _fetch_route(start: Location, finish: Location) -> Route:
    body = _send(
        "POST",
        DIRECTIONS_URL,
        "Directions",
        # Turn-by-turn instructions are never used; elevation, extra_info and maneuvers are already off by default.
        json={"coordinates": [[start.lng, start.lat], [finish.lng, finish.lat]], "instructions": False},
    )
    try:
        feature = body["features"][0]
        coordinates = feature["geometry"]["coordinates"]
        meters = float(feature["properties"]["summary"]["distance"])
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise OrsError("Directions response is missing the route.") from exc
    if not isinstance(coordinates, list) or len(coordinates) < 2:
        raise OrsError("Directions response has no route line.")
    return Route(coordinates=_rounded(coordinates), distance_miles=meters / METERS_PER_MILE)


def _fetch_osrm_route(start: Location, finish: Location) -> Route:
    url = f"{OSRM_ROUTE_URL}/{start.lng},{start.lat};{finish.lng},{finish.lat}"
    body = _send("GET", url, "OSRM route", auth=False, params={"overview": "full", "geometries": "geojson"})
    if body.get("code") != "Ok":
        raise OrsError(f"OSRM route answered {body.get('code')!r}.")
    try:
        route = body["routes"][0]
        coordinates = route["geometry"]["coordinates"]
        meters = float(route["distance"])
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise OrsError("OSRM response is missing the route.") from exc
    if not isinstance(coordinates, list) or len(coordinates) < 2:
        raise OrsError("OSRM response has no route line.")
    return Route(coordinates=_rounded(coordinates), distance_miles=meters / METERS_PER_MILE, provider=PROVIDER_OSRM)


def _rounded(coordinates: list) -> list[list[float]]:
    try:
        return [[round(float(p[0]), 5), round(float(p[1]), 5)] for p in coordinates]  # 5 decimals is ~1 m
    except (IndexError, TypeError, ValueError) as exc:
        raise OrsError("Directions response has a bad route line.") from exc
