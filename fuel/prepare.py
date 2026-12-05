"""Offline data preparation: clean the OPIS price list (docs/REQUIREMENTS.md F14)."""

from __future__ import annotations

import csv
from pathlib import Path

US_STATES = frozenset(
    "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND "
    "OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY".split()
)
MIN_PRICE, MAX_PRICE = 1.0, 10.0  # dollars per gallon; anything outside is flagged as odd

STOP_FIELDS = ["id", "name", "address", "city", "state", "price"]


def squash(text: str) -> str:
    """Trim and collapse runs of whitespace."""
    return " ".join((text or "").split())


def read_price_rows(path: Path) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _parse_price(raw: str) -> float | None:
    try:
        price = float(raw)
    except (TypeError, ValueError):
        return None
    return price if MIN_PRICE <= price <= MAX_PRICE else None  # also rejects NaN


def clean_stops(rows: list[dict[str, str]]) -> tuple[list[dict], dict]:
    """
    Trim, keep US rows with a sane price, and merge duplicates.

    Rows with the same OPIS ID, or the same address + city + state, are one stop (also through a chain of such
    links); the lowest-priced row of each group is kept. Returns (stops sorted by id, report).
    """
    report = {"rows_read": len(rows), "non_us": 0, "odd_prices": [], "duplicates": 0}
    candidates = []
    for row in rows:
        stop = {
            "id": squash(row.get("OPIS Truckstop ID", "")),
            "name": squash(row.get("Truckstop Name", "")),
            "address": squash(row.get("Address", "")),
            "city": squash(row.get("City", "")),
            "state": squash(row.get("State", "")).upper(),
        }
        if stop["state"] not in US_STATES:
            report["non_us"] += 1
            continue
        price = _parse_price(squash(row.get("Retail Price", "")))
        if price is None or not stop["id"]:
            report["odd_prices"].append(f'{stop["id"] or "?"} {stop["name"]}: {row.get("Retail Price")!r}')
            continue
        stop["price"] = price
        candidates.append(stop)

    # Union-find over rows linked by a shared ID or a shared address key.
    parent = list(range(len(candidates)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    first_seen: dict[tuple, int] = {}
    for i, stop in enumerate(candidates):
        for key in (("id", stop["id"]), ("addr", stop["address"].upper(), stop["city"].upper(), stop["state"])):
            if key in first_seen:
                parent[find(i)] = find(first_seen[key])
            else:
                first_seen[key] = i

    best: dict[int, dict] = {}
    for i, stop in enumerate(candidates):
        root = find(i)
        if root not in best or stop["price"] < best[root]["price"]:
            best[root] = stop
    report["duplicates"] = len(candidates) - len(best)

    stops = sorted(best.values(), key=lambda s: int(s["id"]) if s["id"].isdigit() else s["id"])
    return stops, report


def write_stops(path: Path, stops: list[dict], fields: list[str] = STOP_FIELDS) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(stops)
