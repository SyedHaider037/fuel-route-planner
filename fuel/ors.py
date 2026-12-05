"""OpenRouteService (api.heigit.org) client. The old api.openrouteservice.org host is shut down."""

from __future__ import annotations

import requests
from django.conf import settings

ORS_API_BASE = "https://api.heigit.org"
GEOCODE_URL = f"{ORS_API_BASE}/pelias/v1/search"


class OrsError(RuntimeError):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def _api_key() -> str:
    if not settings.ORS_API_KEY:
        raise OrsError("ORS_API_KEY is not set.")
    return settings.ORS_API_KEY


def geocode_search(text: str, **params) -> list[dict]:
    """Pelias search; returns the GeoJSON features (possibly empty). Raises OrsError on any failure."""
    try:
        resp = requests.get(
            GEOCODE_URL,
            headers={"Authorization": _api_key()},
            params={"text": text, **params},
            timeout=settings.ORS_TIMEOUT_SECONDS,
        )
    except requests.RequestException as exc:
        raise OrsError(f"Geocoding request failed: {exc.__class__.__name__}.") from exc
    if resp.status_code != 200:
        raise OrsError(f"Geocoding returned HTTP {resp.status_code}.", status=resp.status_code)
    try:
        return resp.json().get("features") or []
    except ValueError as exc:
        raise OrsError("Geocoding returned invalid JSON.") from exc
