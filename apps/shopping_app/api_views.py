from django.db.models import Q
from django.shortcuts import get_object_or_404

from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from drf_yasg import openapi
from drf_yasg.utils import swagger_auto_schema

from apps.shopping_app.models import ShoppingList
from apps.group_app.models import Group
from apps.shopping_app.serializers import ShoppingListSerializer, ShoppingListPatchSerializer
from apps.api.serializers import ErrorResponseSerializer, ListResponseSerializer
from apps.api.constants import ERROR_TYPES
from apps.api.exceptions import error_response
from apps.api.pagination import paginated_response


ID_PARAMETER = openapi.Parameter('id', openapi.IN_QUERY, description="Shopping list ID.", type=openapi.TYPE_INTEGER, required=True)
GROUP_PARAMETER = openapi.Parameter('group_id', openapi.IN_QUERY, description="Group the list belongs to (you must be a member).", type=openapi.TYPE_INTEGER)


def _int_param(request, name, required=True):
    raw = request.query_params.get(name)
    if raw in (None, ""):
        if required:
            return None, error_response(ERROR_TYPES.ARGS.value, f"'{name}' was not provided.")
        return None, None
    try:
        return int(raw), None
    except (TypeError, ValueError):
        return None, error_response(ERROR_TYPES.ARGS.value, f"'{name}' must be an integer.")


def accessible_lists(user):
    """The user's own lists plus the lists of every group they're a member of."""
    return ShoppingList.objects.filter(Q(user=user) | Q(group__users=user)).distinct()


def _member_group(user, group_id):
    """The group, if the user belongs to it (404 otherwise, so ids can't be probed)."""
    return get_object_or_404(Group, id=group_id, users=user)


class ShoppingListView(APIView):

    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(tags=['Shopping List'], operation_summary="Get a shopping list", manual_parameters=[ID_PARAMETER],
                         responses={200: ShoppingListSerializer, 400: ErrorResponseSerializer, 404: ErrorResponseSerializer})
    def get(self, request):
        list_id, error = _int_param(request, 'id')
        if error:
            return error

        record = get_object_or_404(accessible_lists(request.user), id=list_id)
        return Response(ShoppingListSerializer(record).data, status=status.HTTP_200_OK)

    @swagger_auto_schema(tags=['Shopping List'], operation_summary="Create a shopping list (yours, or a group's)", manual_parameters=[GROUP_PARAMETER],
                         request_body=ShoppingListSerializer, responses={201: ShoppingListSerializer, 400: ErrorResponseSerializer, 404: ErrorResponseSerializer})
    def post(self, request):
        group_id, error = _int_param(request, 'group_id', required=False)
        if error:
            return error

        group = _member_group(request.user, group_id) if group_id is not None else None

        serializer = ShoppingListSerializer(data=request.data, context={'user': request.user, 'group': group})
        if not serializer.is_valid():
            return Response(ErrorResponseSerializer.from_serializer_errors(serializer).data, status=status.HTTP_400_BAD_REQUEST)

        serializer.save()
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    @swagger_auto_schema(tags=['Shopping List'], operation_summary="Update a shopping list", manual_parameters=[ID_PARAMETER],
                         request_body=ShoppingListPatchSerializer, responses={200: ShoppingListSerializer, 400: ErrorResponseSerializer, 404: ErrorResponseSerializer})
    def patch(self, request):
        list_id, error = _int_param(request, 'id')
        if error:
            return error

        instance = get_object_or_404(accessible_lists(request.user), id=list_id)

        serializer = ShoppingListPatchSerializer(
            instance, data=request.data, partial=True,
            context={'user': request.user, 'group': instance.group},
        )
        if not serializer.is_valid():
            return Response(ErrorResponseSerializer.from_serializer_errors(serializer).data, status=status.HTTP_400_BAD_REQUEST)

        serializer.save()
        return Response(ShoppingListSerializer(instance).data, status=status.HTTP_200_OK)

    @swagger_auto_schema(tags=['Shopping List'], operation_summary="Delete a shopping list", manual_parameters=[ID_PARAMETER],
                         responses={204: openapi.Response(description='Deleted.'), 400: ErrorResponseSerializer, 404: ErrorResponseSerializer})
    def delete(self, request):
        list_id, error = _int_param(request, 'id')
        if error:
            return error

        get_object_or_404(accessible_lists(request.user), id=list_id).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class ShoppingListsView(APIView):

    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        tags=['Shopping List'],
        operation_summary="List shopping lists",
        operation_description="Your own lists, or a group's lists when `group_id` is given (members only).",
        manual_parameters=[
            GROUP_PARAMETER,
            openapi.Parameter('page', openapi.IN_QUERY, description="Page number (default 1).", type=openapi.TYPE_INTEGER),
            openapi.Parameter('page_size', openapi.IN_QUERY, description="Items per page (default 5, max 50).", type=openapi.TYPE_INTEGER),
        ],
        responses={200: ListResponseSerializer, 400: ErrorResponseSerializer, 404: ErrorResponseSerializer},
    )
    def get(self, request):
        group_id, error = _int_param(request, 'group_id', required=False)
        if error:
            return error

        if group_id is not None:
            query = _member_group(request.user, group_id).shopping_lists.all()
        else:
            query = request.user.shopping_lists.all()

        query = query.prefetch_related('shopping_ingredients__ingredient', 'shopping_ingredients__ingredient_matched').order_by('created_at')
        return paginated_response(request, query, ShoppingListSerializer)
