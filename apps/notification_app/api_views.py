from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.api.constants import ERROR_TYPES
from apps.api.exceptions import error_response
from apps.api.pagination import paginated_response
from apps.api.serializers import ErrorResponseSerializer, IdListInputSerializer

from .models import Notification
from .serializers import NotificationSerializer, NotificationPatchSerializer


def _notification_id(request):
    raw = request.query_params.get('id')
    try:
        return int(raw), None
    except (TypeError, ValueError):
        return None, error_response(ERROR_TYPES.ARGS.value, "Notification id not supplied or invalid.")


###
#   Notifications
##


class NotificationView(APIView):

    permission_classes = [IsAuthenticated]

    def get(self, request):
        notification_id, error = _notification_id(request)
        if error:
            return error
        instance = get_object_or_404(Notification, id=notification_id, to_user=request.user)
        return Response(NotificationSerializer(instance).data, status=status.HTTP_200_OK)

    def patch(self, request):
        notification_id, error = _notification_id(request)
        if error:
            return error

        instance = get_object_or_404(Notification, id=notification_id, to_user=request.user)

        serializer = NotificationPatchSerializer(instance, data=request.data, partial=True)
        if not serializer.is_valid():
            return Response(ErrorResponseSerializer.from_serializer_errors(serializer).data, status=status.HTTP_400_BAD_REQUEST)

        serializer.save()
        return Response(serializer.data, status=status.HTTP_200_OK)

    def delete(self, request):
        notification_id, error = _notification_id(request)
        if error:
            return error

        get_object_or_404(Notification, id=notification_id, to_user=request.user).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class NotificationListView(APIView):

    permission_classes = [IsAuthenticated]

    def get(self, request):
        """Paginated list of the authenticated user's notifications, newest first."""
        query = Notification.objects.filter(to_user=request.user).order_by("-created_at")
        return paginated_response(request, query, NotificationSerializer)

    def patch(self, request):
        """Mark the notifications in ``{"ids": [...]}`` as seen."""
        serializer = IdListInputSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(ErrorResponseSerializer.from_serializer_errors(serializer).data, status=status.HTTP_400_BAD_REQUEST)

        Notification.objects.filter(to_user=request.user, id__in=serializer.validated_data['ids']).update(seen=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    def delete(self, request):
        """Delete the notifications in ``{"ids": [...]}``."""
        serializer = IdListInputSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(ErrorResponseSerializer.from_serializer_errors(serializer).data, status=status.HTTP_400_BAD_REQUEST)

        Notification.objects.filter(to_user=request.user, id__in=serializer.validated_data['ids']).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
