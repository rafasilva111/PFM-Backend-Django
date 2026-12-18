"""
One error format for the whole API.

Every error response is ``{"errors": {<TYPE>: [<message>, ...], ...}}``, the same
shape ``ErrorResponseSerializer`` produces, whatever raised it.
"""

import logging

from django.core.exceptions import ObjectDoesNotExist
from rest_framework import exceptions, status
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError

from apps.api.constants import ERROR_TYPES

logger = logging.getLogger(__name__)

_TYPE_BY_EXCEPTION = (
    (exceptions.NotAuthenticated, "AUTH"),
    (exceptions.AuthenticationFailed, "AUTH"),
    (InvalidToken, "AUTH"),
    (exceptions.PermissionDenied, ERROR_TYPES.PERMISSION.value),
    (exceptions.NotFound, ERROR_TYPES.MISSING_MODEL.value),
    (exceptions.Throttled, ERROR_TYPES.RESOURCE_LIMIT.value),
    (exceptions.MethodNotAllowed, ERROR_TYPES.ARGS.value),
    (exceptions.ParseError, ERROR_TYPES.ARGS.value),
    (exceptions.UnsupportedMediaType, ERROR_TYPES.ARGS.value),
)


def _as_list(value):
    return [str(v) for v in value] if isinstance(value, (list, tuple)) else [str(value)]


def api_exception_handler(exc, context):
    # A model lookup that escaped a view is a 404, not a 500.
    if isinstance(exc, ObjectDoesNotExist):
        exc = exceptions.NotFound(str(exc) or "Not found.")
    if isinstance(exc, TokenError):
        exc = exceptions.ValidationError({ERROR_TYPES.ARGS.value: [str(exc)]})

    response = drf_exception_handler(exc, context)
    if response is None:
        # Unhandled: let Django log it and return a generic 500.
        return None

    data = response.data
    if isinstance(exc, exceptions.ValidationError):
        if isinstance(data, dict):
            errors = {key: _as_list(value) if not isinstance(value, dict) else value for key, value in data.items()}
        else:
            errors = {ERROR_TYPES.ARGS.value: _as_list(data)}
    else:
        error_type = next((t for cls, t in _TYPE_BY_EXCEPTION if isinstance(exc, cls)), ERROR_TYPES.INTERNAL.value)
        message = data.get("detail", data) if isinstance(data, dict) else data
        errors = {error_type: _as_list(message)}

    response.data = {"errors": errors}
    return response


def error_response(error_type, message, http_status=status.HTTP_400_BAD_REQUEST):
    """Shortcut for returning a single error in the standard shape."""
    return Response({"errors": {error_type: [message]}}, status=http_status)
