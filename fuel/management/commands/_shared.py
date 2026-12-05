"""Arguments and file checks shared by prepare_stops and geocode_unplaced (Django skips "_" modules)."""

from pathlib import Path

from django.conf import settings
from django.core.management.base import CommandError

from fuel.prepare import CENSUS_COUSUBS_URL, CENSUS_PLACES_URL, load_census

DATA = Path(settings.BASE_DIR) / "data"


def add_source_arguments(parser) -> None:
    parser.add_argument("--prices", type=Path, default=DATA / "fuel_prices.csv")
    parser.add_argument("--census", type=Path, default=DATA / "raw" / "2026_Gaz_place_national.txt")
    parser.add_argument("--cousubs", type=Path, default=DATA / "raw" / "2026_Gaz_cousubs_national.txt")
    parser.add_argument("--fallbacks", type=Path, default=DATA / "fallback_places.csv")


def load_census_or_explain(census: Path, cousubs: Path) -> dict:
    for path, url in ((census, CENSUS_PLACES_URL), (cousubs, CENSUS_COUSUBS_URL)):
        if not path.exists():
            raise CommandError(f"Census file not found at {path}. Download and unzip {url}")
    return load_census(census, cousubs)
