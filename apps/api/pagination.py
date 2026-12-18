"""
Shared pagination for list endpoints.

Keeps the ``{"_metadata": {...}, "result": [...]}`` shape the Android client uses,
validates ``page`` / ``page_size`` (400 instead of 500 on bad input, capped size),
and builds next/previous links that keep every other query parameter.
"""

from django.core.paginator import EmptyPage, Paginator
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from apps.api.constants import ERROR_TYPES

DEFAULT_PAGE_SIZE = 5
MAX_PAGE_SIZE = 50


def _positive_int(request, name, default, maximum=None):
    raw = request.query_params.get(name) if hasattr(request, "query_params") else request.GET.get(name)
    if raw in (None, ""):
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise ValidationError({ERROR_TYPES.PAGINATION.value: [f"'{name}' must be a positive integer."]})
    if value < 1:
        raise ValidationError({ERROR_TYPES.PAGINATION.value: [f"'{name}' must be a positive integer."]})
    if maximum is not None and value > maximum:
        raise ValidationError({ERROR_TYPES.PAGINATION.value: [f"'{name}' must be at most {maximum}."]})
    return value


def _page_url(request, page_number):
    params = request.GET.copy()
    params["page"] = page_number
    return request.build_absolute_uri(f"{request.path}?{params.urlencode()}")


def build_list_payload(request, page_obj, data):
    paginator = page_obj.paginator
    page = page_obj.number
    return {
        "_metadata": {
            "page": page,
            "page_size": paginator.per_page,
            "total_pages": paginator.num_pages,
            "total_items": paginator.count,
            "current_page": _page_url(request, page),
            "next_page": _page_url(request, page + 1) if page_obj.has_next() else None,
            "previous_page": _page_url(request, page - 1) if page_obj.has_previous() else None,
        },
        "result": data,
    }


def paginate(request, queryset, default_page_size=DEFAULT_PAGE_SIZE):
    """Return the requested ``Page`` of ``queryset``; raises ValidationError on bad params."""
    page = _positive_int(request, "page", 1)
    page_size = _positive_int(request, "page_size", default_page_size, MAX_PAGE_SIZE)
    paginator = Paginator(queryset, page_size, allow_empty_first_page=True)
    try:
        return paginator.page(page)
    except EmptyPage:
        raise ValidationError({ERROR_TYPES.PAGINATION.value: ["Page does not exist."]})


def paginated_response(request, queryset, serializer_class, context=None, default_page_size=DEFAULT_PAGE_SIZE):
    """Paginate ``queryset``, serialize it with ``serializer_class`` and return the list Response."""
    page_obj = paginate(request, queryset, default_page_size)
    data = serializer_class(page_obj.object_list, many=True, context=context or {}).data
    return Response(build_list_payload(request, page_obj, data), status=status.HTTP_200_OK)
