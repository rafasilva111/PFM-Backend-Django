from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404

from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from drf_yasg import openapi
from drf_yasg.utils import swagger_auto_schema

from apps.group_app.models import Group, GroupInvite
from apps.group_app.serializers import GroupSerializer, GroupInviteSerializer
from apps.api.serializers import ErrorResponseSerializer, ListResponseSerializer
from apps.api.constants import ERROR_TYPES
from apps.api.exceptions import error_response
from apps.api.pagination import paginated_response


PAGINATION_PARAMETERS = [
    openapi.Parameter('page', openapi.IN_QUERY, description="Page number (default 1).", type=openapi.TYPE_INTEGER),
    openapi.Parameter('page_size', openapi.IN_QUERY, description="Items per page (default 5, max 50).", type=openapi.TYPE_INTEGER),
]
ID_PARAMETER = openapi.Parameter('id', openapi.IN_QUERY, description="Group ID.", type=openapi.TYPE_INTEGER, required=True)


def _int_param(request, name):
    raw = request.query_params.get(name)
    try:
        return int(raw), None
    except (TypeError, ValueError):
        return None, error_response(ERROR_TYPES.ARGS.value, f"'{name}' was not provided or is not an integer.")


class GroupView(APIView):
    """Create, read, update and delete the app groups the user belongs to."""

    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(tags=['Group'], operation_summary="Get one of your groups", manual_parameters=[ID_PARAMETER],
                         responses={200: GroupSerializer, 400: ErrorResponseSerializer, 404: ErrorResponseSerializer})
    def get(self, request):
        group_id, error = _int_param(request, 'id')
        if error:
            return error

        record = get_object_or_404(Group, id=group_id, users=request.user)
        return Response(GroupSerializer(record).data, status=status.HTTP_200_OK)

    @swagger_auto_schema(tags=['Group'], operation_summary="Create a group", request_body=GroupSerializer,
                         responses={201: GroupSerializer, 400: ErrorResponseSerializer})
    def post(self, request):
        serializer = GroupSerializer(data=request.data, context={'user': request.user})
        if not serializer.is_valid():
            return Response(ErrorResponseSerializer.from_serializer_errors(serializer).data, status=status.HTTP_400_BAD_REQUEST)

        serializer.save()
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    @swagger_auto_schema(tags=['Group'], operation_summary="Update a group (owner or admins)", manual_parameters=[ID_PARAMETER],
                         request_body=GroupSerializer, responses={200: GroupSerializer, 400: ErrorResponseSerializer, 404: ErrorResponseSerializer})
    def patch(self, request):
        group_id, error = _int_param(request, 'id')
        if error:
            return error

        instance = get_object_or_404(
            Group.objects.filter(Q(owner=request.user) | Q(admins=request.user)).distinct(), id=group_id
        )

        serializer = GroupSerializer(instance, data=request.data, partial=True, context={'user': request.user})
        if not serializer.is_valid():
            return Response(ErrorResponseSerializer.from_serializer_errors(serializer).data, status=status.HTTP_400_BAD_REQUEST)

        serializer.save()
        return Response(GroupSerializer(instance).data, status=status.HTTP_200_OK)

    @swagger_auto_schema(tags=['Group'], operation_summary="Delete a group (owner only)", manual_parameters=[ID_PARAMETER],
                         responses={204: openapi.Response(description='Deleted.'), 400: ErrorResponseSerializer, 404: ErrorResponseSerializer})
    def delete(self, request):
        group_id, error = _int_param(request, 'id')
        if error:
            return error

        get_object_or_404(Group, owner=request.user, id=group_id).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class GroupListView(APIView):

    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(tags=['Group'], operation_summary="List the groups you belong to", manual_parameters=PAGINATION_PARAMETERS,
                         responses={200: ListResponseSerializer, 400: ErrorResponseSerializer})
    def get(self, request):
        # ``app_groups`` are the app's groups; ``user.groups`` are Django permission groups.
        query = request.user.app_groups.all().prefetch_related('users', 'admins').order_by('id')
        return paginated_response(request, query, GroupSerializer)


class GroupInviteView(APIView):

    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(tags=['Group Invite'], operation_summary="Invite a user to a group (owner or admins)",
                         request_body=GroupInviteSerializer, responses={201: GroupInviteSerializer, 400: ErrorResponseSerializer})
    def post(self, request):
        serializer = GroupInviteSerializer(data=request.data, context={'user': request.user})
        if not serializer.is_valid():
            return Response(ErrorResponseSerializer.from_serializer_errors(serializer).data, status=status.HTTP_400_BAD_REQUEST)

        invite = serializer.save()
        return Response(GroupInviteSerializer(invite).data, status=status.HTTP_201_CREATED)

    @swagger_auto_schema(tags=['Group Invite'], operation_summary="Accept an invite you received",
                         manual_parameters=[openapi.Parameter('id', openapi.IN_QUERY, description="Invite ID.", type=openapi.TYPE_INTEGER, required=True)],
                         responses={200: GroupSerializer, 400: ErrorResponseSerializer, 404: ErrorResponseSerializer})
    def patch(self, request):
        invite_id, error = _int_param(request, 'id')
        if error:
            return error

        invite = get_object_or_404(GroupInvite.objects.select_related('inviter'), invited=request.user, id=invite_id)
        group = invite.inviter
        with transaction.atomic():
            group.users.add(request.user)
            invite.delete()

        return Response(GroupSerializer(group).data, status=status.HTTP_200_OK)

    @swagger_auto_schema(tags=['Group Invite'], operation_summary="Decline an invite you received",
                         manual_parameters=[openapi.Parameter('id', openapi.IN_QUERY, description="Invite ID.", type=openapi.TYPE_INTEGER, required=True)],
                         responses={204: openapi.Response(description='Deleted.'), 400: ErrorResponseSerializer, 404: ErrorResponseSerializer})
    def delete(self, request):
        invite_id, error = _int_param(request, 'id')
        if error:
            return error

        get_object_or_404(GroupInvite, invited=request.user, id=invite_id).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class GroupInvitesView(APIView):

    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(tags=['Group Invite'], operation_summary="List the group invites you received", manual_parameters=PAGINATION_PARAMETERS,
                         responses={200: ListResponseSerializer, 400: ErrorResponseSerializer})
    def get(self, request):
        query = request.user.invites.all().order_by('-created_at')
        return paginated_response(request, query, GroupInviteSerializer)
