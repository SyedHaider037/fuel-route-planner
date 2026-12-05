"""DRF errors raised outside the view's own handling (bad JSON, wrong method or media type), in our error shape."""

from rest_framework.exceptions import ParseError
from rest_framework.views import exception_handler as drf_exception_handler


def exception_handler(exc, context):
    response = drf_exception_handler(exc, context)
    if response is not None:
        if isinstance(exc, ParseError):
            code, message = "INVALID_REQUEST", "Request body is not valid JSON."
        elif response.status_code == 415:
            code, message = "INVALID_REQUEST", "Send the body as JSON (Content-Type: application/json)."
        else:
            code, message = exc.default_code.upper(), str(getattr(exc, "detail", exc))
        response.data = {"error": {"code": code, "message": message}}
    return response
