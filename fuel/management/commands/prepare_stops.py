from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from fuel.prepare import clean_stops, read_price_rows, write_stops


class Command(BaseCommand):
    help = "Clean data/fuel_prices.csv into data/stops.csv and print a report."

    def add_arguments(self, parser):
        data = Path(settings.BASE_DIR) / "data"
        parser.add_argument("--prices", type=Path, default=data / "fuel_prices.csv")
        parser.add_argument("--out", type=Path, default=data / "stops.csv")

    def handle(self, *args, prices: Path, out: Path, **options):
        stops, report = clean_stops(read_price_rows(prices))
        write_stops(out, stops)

        line = "{:<21}{}".format
        self.stdout.write(line("Rows read:", report["rows_read"]))
        self.stdout.write(line("Non-US rows dropped:", report["non_us"]))
        self.stdout.write(line("Odd prices flagged:", len(report["odd_prices"])))
        for flagged in report["odd_prices"]:
            self.stdout.write(f"  - {flagged}")
        self.stdout.write(line("Duplicates merged:", report["duplicates"]))
        self.stdout.write(self.style.SUCCESS(f"Wrote {len(stops)} stops to {out}"))
