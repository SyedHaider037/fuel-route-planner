from __future__ import annotations

import logging
from urllib.parse import urlencode

from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_GET
from rest_framework import status
from rest_framework.decorators import api_view, parser_classes
from rest_framework.exceptions import APIException
from rest_framework.parsers import JSONParser
from rest_framework.request import Request
from rest_framework.response import Response

from .ors import LocationNotFound, NoRoute, OrsConfigError, OrsError, OrsTimeout
from .planner import NoFuelInRange
from .trip import SamePlace, plan_trip

logger = logging.getLogger(__name__)

MAX_LOCATION_LENGTH = 200


class InvalidRequest(ValueError):
    pass


def error(http_status: int, code: str, message: str) -> Response:
    return Response({"error": {"code": code, "message": message}}, status=http_status)


def _location(data: dict, key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise InvalidRequest(f"'{key}' is required and must be a non-empty string.")
    if len(value) > MAX_LOCATION_LENGTH:
        raise InvalidRequest(f"'{key}' must be at most {MAX_LOCATION_LENGTH} characters.")
    return value.strip()


@api_view(["POST"])
@parser_classes([JSONParser])
def route(request: Request) -> Response:
    """
    POST /api/route/  {"start": "Chicago, IL", "finish": "Dallas, TX"}

    Returns the route line, the fuel stops to buy at (cheapest plan) and the total fuel cost.
    """
    try:
        if not isinstance(request.data, dict):
            raise InvalidRequest("Request body must be a JSON object.")
        start, finish = _location(request.data, "start"), _location(request.data, "finish")
        body = plan_trip(start, finish)
        route = body.pop("route")  # keep the large route line last
        body["map_url"] = request.build_absolute_uri(reverse("map") + "?" + urlencode({"start": start, "finish": finish}))
        body["route"] = route
        return Response(body)
    except (InvalidRequest, SamePlace) as exc:
        return error(status.HTTP_400_BAD_REQUEST, "INVALID_REQUEST", str(exc))
    except LocationNotFound as exc:
        return error(status.HTTP_422_UNPROCESSABLE_ENTITY, "LOCATION_NOT_FOUND", str(exc))
    except NoRoute as exc:
        return error(status.HTTP_422_UNPROCESSABLE_ENTITY, "NO_ROUTE", str(exc))
    except NoFuelInRange as exc:
        return error(status.HTTP_422_UNPROCESSABLE_ENTITY, "NO_FUEL_IN_RANGE", str(exc))
    except OrsTimeout:
        return error(status.HTTP_504_GATEWAY_TIMEOUT, "UPSTREAM_TIMEOUT", "The routing service timed out. Try again.")
    except OrsConfigError:  # routing falls back to OSRM without a key, so only geocoding free text gets here
        logger.warning("ORS_API_KEY is not set; free-text locations cannot be geocoded.")
        return error(status.HTTP_503_SERVICE_UNAVAILABLE, "GEOCODER_UNAVAILABLE",
                     'This server has no geocoder key. Write locations as "City, ST" or "lat,lng".')
    except OrsError as exc:
        logger.warning("Routing service failed: %s", exc)  # never contains the key: it is only sent as a header
        return error(status.HTTP_502_BAD_GATEWAY, "UPSTREAM_ERROR",
                     "The routing service failed or is over its quota. Try again later.")
    except APIException:
        raise  # bad JSON, wrong media type: shaped by fuel.api_errors
    except Exception:
        logger.exception("Unexpected error while planning a route")
        return error(status.HTTP_500_INTERNAL_SERVER_ERROR, "INTERNAL_ERROR", "Unexpected server error.")


@require_GET
def map_page(request):
    """GET /: a Leaflet page that calls the API and draws the route, the fuel stops and the total."""
    return render(request, "fuel/map.html")
