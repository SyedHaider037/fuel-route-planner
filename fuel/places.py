"""Resolve a location to a point: "City, ST" from the local Census table (no API call), anything else via ORS."""

from __future__ import annotations

import csv
import re
from functools import cache
from pathlib import Path

from django.conf import settings

from . import ors
from .prepare import US_STATES, normalize_place

# "Chicago, IL" or "Chicago, IL, USA". Anything else (addresses, ZIP codes, "Chicago Illinois") goes to the geocoder.
CITY_STATE = re.compile(r"^\s*([^,]+?)\s*,\s*([A-Za-z]{2})\s*(?:,\s*(?:USA?|United States))?\s*$", re.IGNORECASE)
LAT_LNG = re.compile(r"^\s*([-+]?\d{1,3}(?:\.\d+)?)\s*,\s*([-+]?\d{1,3}(?:\.\d+)?)\s*$")
# Rough box around the 50 states (Hawaii to Maine, Florida Keys to Alaska); finer checks are left to the router.
US_LAT, US_LNG = (18.0, 72.0), (-180.0, -65.0)


@cache
def us_places() -> dict[tuple[str, str], tuple[float, float]]:
    """Loaded once per process from the committed data/us_places.csv (names already normalized)."""
    with open(Path(settings.BASE_DIR) / "data" / "us_places.csv", newline="", encoding="utf-8") as f:
        return {(row["name"], row["state"]): (float(row["lat"]), float(row["lng"])) for row in csv.DictReader(f)}


def resolve(text: str) -> ors.Location:
    query = " ".join(text.split())
    if point := LAT_LNG.match(query):
        lat, lng = float(point.group(1)), float(point.group(2))
        if not (US_LAT[0] <= lat <= US_LAT[1] and US_LNG[0] <= lng <= US_LNG[1]):
            raise ors.LocationNotFound(f"{query!r} is not in the USA. Coordinates are read as 'lat,lng'.")
        return ors.Location(query=query, lat=lat, lng=lng)
    match = CITY_STATE.match(query)
    if match and match.group(2).upper() in US_STATES:
        state = match.group(2).upper()
        point = us_places().get((normalize_place(match.group(1)), state))
        if point:
            return ors.Location(query=query, lat=point[0], lng=point[1], state=state)
    return ors.geocode(query)
