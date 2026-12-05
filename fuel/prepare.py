"""Offline data preparation: clean the OPIS price list and add town coordinates (docs/REQUIREMENTS.md F13-F16)."""

from __future__ import annotations

import csv
import re
from pathlib import Path

US_STATES = frozenset(
    "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND "  # noqa: SIM905
    "OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY".split()
)
MIN_PRICE, MAX_PRICE = 1.0, 10.0  # dollars per gallon; anything outside is flagged as odd

STOP_FIELDS = ["id", "name", "address", "city", "state", "price", "lat", "lng"]
PLACE_FIELDS = ["name", "state", "lat", "lng"]
FALLBACK_FIELDS = ["city", "state", "lat", "lng", "label"]
UNPLACED_FIELDS = ["id", "name", "address", "city", "state", "price"]

GAZETTEER_URL = "https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2026_Gazetteer/"
CENSUS_PLACES_URL = GAZETTEER_URL + "2026_Gaz_place_national.zip"
CENSUS_COUSUBS_URL = GAZETTEER_URL + "2026_Gaz_cousubs_national.zip"
# Census type words at the end of a place or county-subdivision name (case-sensitive: "Carson City" keeps its
# "City"). Longest first.
_CENSUS_SUFFIXES = (
    " city and borough", " metropolitan government", " consolidated government", " unified government",
    " charter township", " metro government", " urban county", " municipality", " zona urbana", " corporation",
    " plantation", " comunidad", " township", " precinct", " district", " borough", " village", " subarea",
    " city", " town", " CDP", " CCD", " UT",
)
_PARENS = re.compile(r"\s*\(([^)]*)\)")
_ABBREVIATIONS = {"st": "saint", "ste": "sainte", "ft": "fort", "mt": "mount"}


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


def normalize_place(name: str) -> str:
    """
    Matching key for a town name. "St. Louis" and "Saint Louis" both become "saintlouis"; spaces are dropped so
    "Mc Calla" meets "McCalla" and "De Forest" meets "DeForest".
    """
    text = re.sub(r"[-/]", " ", (name or "").lower())
    text = re.sub(r"[^a-z0-9 ]", "", text)
    return "".join(_ABBREVIATIONS.get(word, word) for word in text.split())


def census_names(raw_name: str) -> tuple[str, list[str]]:
    """(main name, aliases) for a Census NAME such as "Louisville/Jefferson County metro government (balance)"."""
    aliases = [alias for alias in _PARENS.findall(raw_name) if alias != "balance"]
    name = _PARENS.sub("", raw_name).strip()
    for suffix in _CENSUS_SUFFIXES:
        if name.endswith(suffix):
            name = name[: -len(suffix)]
            break
    parts = re.split(r"[-/]", name)
    if len(parts) > 1:  # "Nashville-Davidson" is also found as "Nashville"
        aliases += [part for part in parts if part.strip()]
    if name.startswith(("Town of ", "City of ", "Village of ")):  # "Town of Pecos" is also "Pecos"
        aliases.append(name.split(" of ", 1)[1])
    if name.endswith(" City"):  # "Boise City" is also "Boise"
        aliases.append(name[: -len(" City")])
    return name, aliases


def load_census_places(path: Path) -> dict[tuple[str, str], tuple[float, float]]:
    """
    (normalized name, state) -> (lat, lng) from a pipe-delimited Gazetteer file (places or county subdivisions).

    Main names beat aliases; among equals the place with the larger land area wins.
    """
    main: dict[tuple[str, str], tuple[float, float, float]] = {}
    alias: dict[tuple[str, str], tuple[float, float, float]] = {}
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f, delimiter="|"):
            state = row["USPS"].strip()
            if state not in US_STATES or row["NAME"].startswith("County subdivisions not defined"):
                continue
            point = (float(row["INTPTLAT"]), float(row["INTPTLONG"]), float(row["ALAND"]))
            name, aliases = census_names(row["NAME"].strip())
            for table, names in ((main, [name]), (alias, aliases)):
                for each in names:
                    key = (normalize_place(each), state)
                    if key[0] and (key not in table or point[2] > table[key][2]):
                        table[key] = point
    merged = {**alias, **main}
    return {key: (lat, lng) for key, (lat, lng, _) in merged.items()}


def load_census(places_path: Path, cousubs_path: Path) -> dict[tuple[str, str], tuple[float, float]]:
    """Places (cities, towns, CDPs) win over county subdivisions (townships) of the same name."""
    return {**load_census_places(cousubs_path), **load_census_places(places_path)}


def load_fallbacks(path: Path) -> dict[tuple[str, str], tuple[float, float]]:
    """city,state,lat,lng rows (geocoded once, see geocode_unplaced) for towns the Census files do not name."""
    if not path.exists():
        return {}
    with open(path, newline="", encoding="utf-8") as f:
        return {
            (normalize_place(r["city"]), r["state"].strip().upper()): (float(r["lat"]), float(r["lng"]))
            for r in csv.DictReader(f)
        }


def add_coordinates(stops: list[dict], places: dict, fallbacks: dict) -> tuple[list[dict], dict]:
    """Give each stop its town's lat/lng. Returns (located stops, report); unmatched stops are left out."""
    located, report = [], {"census": 0, "fallback": 0, "unmatched": []}
    for stop in stops:
        key = (normalize_place(stop["city"]), stop["state"])
        if key in places:
            point, source = places[key], "census"
        elif key in fallbacks:
            point, source = fallbacks[key], "fallback"
        else:
            report["unmatched"].append(stop)
            continue
        report[source] += 1
        located.append({**stop, "lat": round(point[0], 6), "lng": round(point[1], 6)})
    return located, report


def write_places(path: Path, places: dict, fallbacks: dict) -> None:
    """The local "City, ST" lookup table: Census places plus fallbacks, sorted for stable diffs."""
    merged = {**fallbacks, **places}
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(PLACE_FIELDS)
        for (name, state), (lat, lng) in sorted(merged.items(), key=lambda item: (item[0][1], item[0][0])):
            writer.writerow([name, state, round(lat, 6), round(lng, 6)])


def unplaced_towns(stops: list[dict], places: dict, fallbacks: dict) -> list[tuple[str, str]]:
    """Distinct (city, state) of stops that neither the Census files nor the fallbacks place, in first-seen order."""
    towns: dict[tuple[str, str], tuple[str, str]] = {}
    for stop in stops:
        key = (normalize_place(stop["city"]), stop["state"])
        if key not in places and key not in fallbacks:
            towns.setdefault(key, (stop["city"], stop["state"]))
    return list(towns.values())
