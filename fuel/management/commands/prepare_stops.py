from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from fuel.prepare import (
    CENSUS_PLACES_URL,
    add_coordinates,
    clean_stops,
    load_census_places,
    load_fallbacks,
    read_price_rows,
    write_places,
    write_stops,
)

MIN_MATCH_RATE = 0.98


class Command(BaseCommand):
    help = "Clean data/fuel_prices.csv, add town coordinates, and write data/stops.csv and data/us_places.csv."

    def add_arguments(self, parser):
        data = Path(settings.BASE_DIR) / "data"
        parser.add_argument("--prices", type=Path, default=data / "fuel_prices.csv")
        parser.add_argument("--census", type=Path, default=data / "raw" / "2026_Gaz_place_national.txt")
        parser.add_argument("--fallbacks", type=Path, default=data / "city_fallbacks.csv")
        parser.add_argument("--out", type=Path, default=data / "stops.csv")
        parser.add_argument("--places-out", type=Path, default=data / "us_places.csv")

    def handle(self, *args, prices, census, fallbacks, out, places_out, **options):
        if not census.exists():
            raise CommandError(f"Census places file not found at {census}. Download and unzip {CENSUS_PLACES_URL}")

        stops, report = clean_stops(read_price_rows(prices))
        places, fallback_points = load_census_places(census), load_fallbacks(fallbacks)
        located, coords = add_coordinates(stops, places, fallback_points)
        write_stops(out, located)
        write_places(places_out, places, fallback_points)

        line = "{:<21}{}".format
        self.stdout.write(line("Rows read:", report["rows_read"]))
        self.stdout.write(line("Non-US rows dropped:", report["non_us"]))
        self.stdout.write(line("Odd prices flagged:", len(report["odd_prices"])))
        for flagged in report["odd_prices"]:
            self.stdout.write(f"  - {flagged}")
        self.stdout.write(line("Duplicates merged:", report["duplicates"]))
        self.stdout.write(line("Clean stops:", len(stops)))
        self.stdout.write(line("Census matches:", coords["census"]))
        self.stdout.write(line("Fallback matches:", coords["fallback"]))
        self.stdout.write(line("Unmatched (left out):", len(coords["unmatched"])))
        for missing in coords["unmatched"]:
            self.stdout.write(f"  - {missing}")

        rate = len(located) / len(stops) if stops else 1.0
        style = self.style.SUCCESS if rate >= MIN_MATCH_RATE else self.style.WARNING
        self.stdout.write(style(f"Located {rate:.1%} of stops. Wrote {len(located)} stops to {out}"))
        self.stdout.write(f"Wrote {len(places)} places to {places_out}")
