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


@cache
def us_places() -> dict[tuple[str, str], tuple[float, float]]:
    """Loaded once per process from the committed data/us_places.csv (names already normalized)."""
    with open(Path(settings.BASE_DIR) / "data" / "us_places.csv", newline="", encoding="utf-8") as f:
        return {(row["name"], row["state"]): (float(row["lat"]), float(row["lng"])) for row in csv.DictReader(f)}


def resolve(text: str) -> ors.Location:
    query = " ".join(text.split())
    match = CITY_STATE.match(query)
    if match and match.group(2).upper() in US_STATES:
        state = match.group(2).upper()
        point = us_places().get((normalize_place(match.group(1)), state))
        if point:
            return ors.Location(query=query, lat=point[0], lng=point[1], state=state)
    return ors.geocode(query)
