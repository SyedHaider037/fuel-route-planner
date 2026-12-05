"""
One-off: geocode the towns no Census file names, with the OpenRouteService (Pelias) geocoder.

Results are appended to data/fallback_places.csv, which is committed, so this never has to run again.
Towns already in that file are skipped, so a run stopped by a rate limit can be resumed.
"""

import csv
import time

from django.core.management.base import BaseCommand, CommandError

from fuel.ors import OrsError, geocode_search
from fuel.prepare import FALLBACK_FIELDS, clean_stops, load_fallbacks, normalize_place, read_price_rows, unplaced_towns

from ._shared import add_source_arguments, load_census_or_explain

# Town-level results only: never a street, a venue or a whole county.
TOWN_LAYERS = "locality,localadmin,neighbourhood,borough"


def same_town(city: str, label: str) -> bool:
    """
    The result's name must start with the name asked for: "Pryor Creek" for "Pryor" and "Ellabelle" for "Ellabell"
    pass, but "Des Arc" for "Bois D Arc" and "K. I. Sawyer" for "Sawyer" (the wrong end of the state) do not.
    """
    return normalize_place(label.split(",")[0]).startswith(normalize_place(city))


def find_town(city: str, state: str) -> dict | None:
    """The first US town result in the stop's own state with a matching name, or None."""
    features = geocode_search(f"{city}, {state}", **{"boundary.country": "USA", "layers": TOWN_LAYERS, "size": 5})
    for feature in features:
        props = feature.get("properties") or {}
        coords = (feature.get("geometry") or {}).get("coordinates") or []
        label = props.get("label", "")
        if (props.get("region_a") or "").upper() == state and same_town(city, label) and len(coords) == 2:
            lng, lat = coords
            return {"city": city, "state": state, "lat": round(lat, 6), "lng": round(lng, 6), "label": label}
    return None


class Command(BaseCommand):
    help = "Geocode, once, the stop towns that no Census file names, into data/fallback_places.csv."

    def add_arguments(self, parser):
        add_source_arguments(parser)
        parser.add_argument("--pause", type=float, default=1.0, help="Seconds to wait between calls.")

    def handle(self, *args, prices, census, cousubs, fallbacks, pause, **options):
        places = load_census_or_explain(census, cousubs)
        stops, _ = clean_stops(read_price_rows(prices))
        towns = unplaced_towns(stops, places, load_fallbacks(fallbacks))
        self.stdout.write(f"{len(towns)} towns to geocode.")

        new_file = not fallbacks.exists()
        found, failed = 0, []
        with open(fallbacks, "a", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=FALLBACK_FIELDS)
            if new_file:
                writer.writeheader()
            for i, (city, state) in enumerate(towns):
                if i:
                    time.sleep(pause)
                try:
                    result = find_town(city, state)
                except OrsError as exc:
                    # Rows written so far are kept, so the run can be resumed.
                    raise CommandError(f"Stopped at {city}, {state} after {found} towns: {exc}") from exc
                if result:
                    writer.writerow(result)
                    f.flush()
                    found += 1
                else:
                    failed.append(f"{city}, {state}")

        self.stdout.write(self.style.SUCCESS(f"Geocoded {found} towns into {fallbacks}."))
        if failed:
            self.stdout.write(self.style.WARNING(f"No town match in the right state for {len(failed)}:"))
            for town in failed:
                self.stdout.write(f"  - {town}")
