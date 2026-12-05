from pathlib import Path

from django.core.management.base import BaseCommand

from fuel.prepare import (
    UNPLACED_FIELDS,
    add_coordinates,
    clean_stops,
    load_fallbacks,
    read_price_rows,
    write_places,
    write_stops,
)

from ._shared import DATA, add_source_arguments, load_census_or_explain


class Command(BaseCommand):
    help = (
        "Clean data/fuel_prices.csv, give each stop its town-centre coordinates, and write data/stops.csv, "
        "data/us_places.csv and data/unplaced_stops.csv."
    )

    def add_arguments(self, parser):
        add_source_arguments(parser)
        parser.add_argument("--out", type=Path, default=DATA / "stops.csv")
        parser.add_argument("--places-out", type=Path, default=DATA / "us_places.csv")
        parser.add_argument("--unplaced-out", type=Path, default=DATA / "unplaced_stops.csv")

    def handle(self, *args, prices, census, cousubs, fallbacks, out, places_out, unplaced_out, **options):
        places = load_census_or_explain(census, cousubs)
        fallback_points = load_fallbacks(fallbacks)
        stops, report = clean_stops(read_price_rows(prices))
        located, coords = add_coordinates(stops, places, fallback_points)
        write_stops(out, located)
        write_stops(unplaced_out, coords["unmatched"], UNPLACED_FIELDS)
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
        self.stdout.write(line("Unplaced (left out):", len(coords["unmatched"])))
        for stop in coords["unmatched"]:
            self.stdout.write(f'  - {stop["id"]} {stop["name"]} ({stop["city"]}, {stop["state"]})')

        rate = len(located) / len(stops) if stops else 1.0
        style = self.style.SUCCESS if not coords["unmatched"] else self.style.WARNING
        self.stdout.write(style(f"Located {rate:.1%} of stops. Wrote {len(located)} stops to {out}"))
        self.stdout.write(f"Wrote {len(places) + len(fallback_points)} places to {places_out}")
