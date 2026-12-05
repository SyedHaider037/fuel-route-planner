"""In-memory stop index: which stops lie near a route, and how far along it (docs/ARCHITECTURE.md)."""

from __future__ import annotations

import csv
from functools import cache
from pathlib import Path

import numpy as np
from django.conf import settings

EARTH_RADIUS_MILES = 3958.8
MILES_PER_DEGREE = EARTH_RADIUS_MILES * np.pi / 180  # along a meridian
SEGMENTS_PER_CHUNK = 64  # each chunk only checks the stops inside its own bounding box
START_PRICE_RADIUS_MILES = 25  # the starting tank is priced at the cheapest stop this close to the start


def haversine_miles(lat1, lng1, lat2, lng2):
    lat1, lng1, lat2, lng2 = map(np.radians, (lat1, lng1, lat2, lng2))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lng2 - lng1) / 2) ** 2
    return 2 * EARTH_RADIUS_MILES * np.arcsin(np.sqrt(a))


class StopIndex:
    def __init__(self, stops: list[dict]):
        self.stops = stops
        self.lat = np.array([s["lat"] for s in stops], dtype=float)
        self.lng = np.array([s["lng"] for s in stops], dtype=float)
        self.price = np.array([s["price"] for s in stops], dtype=float)
        self.state = np.array([s.get("state") or "" for s in stops])

    @classmethod
    def from_csv(cls, path: Path) -> StopIndex:
        with open(path, newline="", encoding="utf-8") as f:
            stops = [
                {**row, "id": int(row["id"]), "price": float(row["price"]), "lat": float(row["lat"]),
                 "lng": float(row["lng"])}
                for row in csv.DictReader(f)
            ]
        return cls(stops)

    def along_route(
        self, coordinates: list[list[float]], corridor_miles: float, total_miles: float | None = None
    ) -> list[dict]:
        """
        Stops within `corridor_miles` of the route line, as copies with "mile" (distance along the route) and
        "offset_miles" (distance from it), sorted by mile. `coordinates` are GeoJSON [lng, lat] pairs. If
        `total_miles` is given (the router's own distance), mile markers are scaled to agree with it.

        Stops that share a position (one town centre) all get the same mile, so only the cheapest is kept.
        """
        route = np.asarray(coordinates, dtype=float)
        if len(route) < 2 or not self.stops:
            return []
        lng, lat = route[:, 0], route[:, 1]
        seg_miles = haversine_miles(lat[:-1], lng[:-1], lat[1:], lng[1:])
        start_mile = np.concatenate(([0.0], np.cumsum(seg_miles)[:-1]))
        if total_miles and seg_miles.sum() > 0:
            scale = total_miles / seg_miles.sum()
            seg_miles, start_mile = seg_miles * scale, start_mile * scale

        best_offset = np.full(len(self.stops), np.inf)
        best_mile = np.zeros(len(self.stops))
        pad_lat = corridor_miles / MILES_PER_DEGREE
        for first in range(0, len(route) - 1, SEGMENTS_PER_CHUNK):
            seg = slice(first, min(first + SEGMENTS_PER_CHUNK, len(route) - 1))
            pts = route[first : seg.stop + 1]
            ref_cos = np.cos(np.radians(pts[:, 1].mean()))
            pad_lng = pad_lat / max(np.cos(np.radians(np.abs(pts[:, 1]).max() + pad_lat)), 0.01)
            near = np.flatnonzero(
                (self.lat >= pts[:, 1].min() - pad_lat) & (self.lat <= pts[:, 1].max() + pad_lat)
                & (self.lng >= pts[:, 0].min() - pad_lng) & (self.lng <= pts[:, 0].max() + pad_lng)
            )
            if not len(near):
                continue
            # Local flat projection in miles (good to well under a mile at corridor scale).
            ax, ay = lng[seg] * ref_cos * MILES_PER_DEGREE, lat[seg] * MILES_PER_DEGREE
            bx = lng[seg.start + 1 : seg.stop + 1] * ref_cos * MILES_PER_DEGREE
            by = lat[seg.start + 1 : seg.stop + 1] * MILES_PER_DEGREE
            px = (self.lng[near] * ref_cos * MILES_PER_DEGREE)[:, None]
            py = (self.lat[near] * MILES_PER_DEGREE)[:, None]
            dx, dy = bx - ax, by - ay
            length2 = dx * dx + dy * dy
            # Nearest point on each segment, not the nearest vertex: ORS vertices can be miles apart.
            t = np.clip(np.divide((px - ax) * dx + (py - ay) * dy, length2, out=np.zeros_like(px * dx),
                                  where=length2 > 0), 0, 1)
            offset = np.hypot(px - (ax + t * dx), py - (ay + t * dy))
            k = offset.argmin(axis=1)
            rows = np.arange(len(near))
            chunk_offset = offset[rows, k]
            chunk_mile = start_mile[seg][k] + t[rows, k] * seg_miles[seg][k]
            better = chunk_offset < best_offset[near]
            best_offset[near[better]] = chunk_offset[better]
            best_mile[near[better]] = chunk_mile[better]

        cheapest_here: dict[tuple[float, float], int] = {}
        for i in np.flatnonzero(best_offset <= corridor_miles):
            key = (self.lat[i], self.lng[i])
            j = cheapest_here.get(key)
            if j is None or (self.price[i], self.stops[i]["id"]) < (self.price[j], self.stops[j]["id"]):
                cheapest_here[key] = i
        found = [
            {**self.stops[i], "mile": float(best_mile[i]), "offset_miles": float(best_offset[i])}
            for i in cheapest_here.values()
        ]
        return sorted(found, key=lambda s: (s["mile"], s["price"]))


    def start_price(self, lat: float, lng: float, state: str | None) -> tuple[float, dict]:
        """
        (price per gallon, how it was chosen) for the fuel already in the tank at the start: the cheapest stop within
        START_PRICE_RADIUS_MILES of the start; else the average price in the start's state; else the overall average.
        """
        distance = haversine_miles(lat, lng, self.lat, self.lng)
        near = np.flatnonzero(distance <= START_PRICE_RADIUS_MILES)
        if len(near):
            i = near[np.lexsort((distance[near], self.price[near]))[0]]  # cheapest, then nearest
            stop = self.stops[i]
            return float(self.price[i]), {
                "basis": f"cheapest stop within {START_PRICE_RADIUS_MILES} miles of the start",
                "stop": {"id": stop["id"], "name": stop["name"], "city": stop.get("city"), "state": stop.get("state"),
                         "miles_from_start": round(float(distance[i]), 1)},
            }
        in_state = self.price[self.state == (state or "").upper()] if state else self.price[:0]
        if len(in_state):
            return float(in_state.mean()), {"basis": f"average price in {state.upper()} (no stop within "
                                                     f"{START_PRICE_RADIUS_MILES} miles)", "stop": None}
        return float(self.price.mean()), {"basis": "average price of all stops", "stop": None}


@cache
def get_stop_index() -> StopIndex:
    """Loaded once per process from the committed data/stops.csv."""
    return StopIndex.from_csv(Path(settings.BASE_DIR) / "data" / "stops.csv")
