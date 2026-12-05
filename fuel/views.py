from __future__ import annotations

from rest_framework import status
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser
from rest_framework.request import Request
from rest_framework.response import Response

from .trip import SamePlace, plan_trip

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
        return Response(plan_trip(start, finish))
    except (InvalidRequest, SamePlace) as exc:
        return error(status.HTTP_400_BAD_REQUEST, "INVALID_REQUEST", str(exc))
