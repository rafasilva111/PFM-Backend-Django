###
#       General imports
##

import logging

from django.contrib.auth import authenticate
from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Exists, OuterRef, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone

from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.serializers import TokenRefreshSerializer
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenRefreshView

from drf_yasg import openapi
from drf_yasg.utils import swagger_auto_schema

###
#       App specific imports
##

from apps.user_app.models import User, Follow, FollowRequest
from apps.user_app.serializers import (
    UserSerializer, UserSimpleSerializer, UserPatchSerializer, UserToFollowSerializer,
    FollowRequestSerializer, GoalSerializer, IdealWeightSerializer,
)
from apps.user_app.google_auth import (
    GoogleAuthDisabled, GoogleAuthUnavailable, InvalidGoogleToken, verify_google_token,
)
from apps.user_app.functions import MissingBiodataError, calculate_bmi, fitness_report
from apps.api.serializers import (
    GoogleTokenSerializer, LoginSerializer, LogoutSerializer, TokenSerializer, SuccessResponseSerializer,
    ErrorResponseSerializer, ListResponseSerializer, IdResponseSerializer,
)
from apps.api.constants import ERROR_TYPES, RESPONSE_CODES
from apps.api.exceptions import error_response
from apps.api.pagination import paginated_response

logger = logging.getLogger(__name__)

# Accounts that never show up in user search / suggestions.
HIDDEN_USER_TYPES = (User.UserType.APP_ADMIN, User.UserType.APP_STAFF)

PAGINATION_PARAMETERS = [
    openapi.Parameter('page', openapi.IN_QUERY, description="Page number (default 1).", type=openapi.TYPE_INTEGER),
    openapi.Parameter('page_size', openapi.IN_QUERY, description="Items per page (default 5, max 50).", type=openapi.TYPE_INTEGER),
]


def _int_param(request, name, required=True):
    """Parse an integer query parameter. Returns (value, error_response)."""
    raw = request.query_params.get(name)
    if raw in (None, ""):
        if required:
            return None, error_response(ERROR_TYPES.ARGS.value, f"Missing param {name}.")
        return None, None
    try:
        return int(raw), None
    except (TypeError, ValueError):
        return None, error_response(ERROR_TYPES.ARGS.value, f"'{name}' must be an integer.")


def _visible_users():
    return User.objects.filter(is_active=True).exclude(type__in=HIDDEN_USER_TYPES).exclude(is_superuser=True)


def _can_see_social_graph(viewer, owner):
    """A private profile's follows/followers are only visible to the owner and their followers."""
    if owner == viewer or owner.profile_type != User.ProfileType.PRIVATE:
        return True
    return Follow.objects.filter(follower=viewer, followed=owner).exists()


###
#   Auth
##

class LoginView(APIView):
    """
    View for user login authentication.

    - Accepts POST requests with email and password.
    - Returns a token for successful authentication.
    - Throttled (scope ``login``) against password guessing.
    """

    permission_classes = [AllowAny]
    throttle_scope = 'login'

    @swagger_auto_schema(
        tags=['Auth'],
        operation_id="login",
        request_body=LoginSerializer,
        responses={
            200: TokenSerializer,
            400: ErrorResponseSerializer,
            401: ErrorResponseSerializer,
            429: ErrorResponseSerializer,
        }
    )
    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(ErrorResponseSerializer.from_serializer_errors(serializer).data, status=status.HTTP_400_BAD_REQUEST)

        user = authenticate(
            request,
            username=serializer.validated_data['email'],
            password=serializer.validated_data['password'],
        )
        if not user:
            return Response(ErrorResponseSerializer.from_dict({'auth': ['Invalid email or password']}).data, status=status.HTTP_401_UNAUTHORIZED)

        return Response(TokenSerializer.for_user(user).data, status=status.HTTP_200_OK)


def _google_identity(request):
    """
    Verify the ``id_token`` in the request body. Returns (identity, error_response).

    A bad Google token is a 400, not a 401: the app answers a 401 by refreshing its own session.
    """
    serializer = GoogleTokenSerializer(data=request.data)
    if not serializer.is_valid():
        return None, Response(ErrorResponseSerializer.from_serializer_errors(serializer).data, status=status.HTTP_400_BAD_REQUEST)

    try:
        return verify_google_token(serializer.validated_data['id_token']), None
    except GoogleAuthDisabled:
        message = "Google sign-in is not available."
    except GoogleAuthUnavailable:
        logger.warning("Could not reach Google to verify an ID token", exc_info=True)
        message = "Google sign-in is temporarily unavailable."
    except InvalidGoogleToken:
        return None, error_response(ERROR_TYPES.ARGS.value, "Invalid Google token.")
    return None, error_response(ERROR_TYPES.INTERNAL.value, message, status.HTTP_503_SERVICE_UNAVAILABLE)


class GoogleLoginView(APIView):
    """
    Log in with a Google ID token, creating the account on first use.

    An existing account with the same email is never linked here: registration does not verify
    emails, so it may belong to someone else. Its owner links Google while logged in.
    """

    permission_classes = [AllowAny]
    throttle_scope = 'login'

    @swagger_auto_schema(
        tags=['Auth'],
        operation_id="google_login",
        request_body=GoogleTokenSerializer,
        responses={
            200: TokenSerializer,
            400: ErrorResponseSerializer,
            403: ErrorResponseSerializer,
            409: openapi.Response(description="The email belongs to an account that is not linked to Google.", schema=ErrorResponseSerializer),
            429: ErrorResponseSerializer,
            503: ErrorResponseSerializer,
        }
    )
    def post(self, request):
        identity, error = _google_identity(request)
        if error:
            return error

        user = User.objects.filter(google_sub=identity.sub).first()
        if user is None:
            user = self._register(identity)
        if user is None:
            return error_response(
                ERROR_TYPES.CONSTRAINT.value,
                "An account with this email already exists. Log in with your password, then connect Google in Settings.",
                status.HTTP_409_CONFLICT,
            )
        if not user.is_active:
            return error_response(ERROR_TYPES.PERMISSION.value, "This account is disabled.", status.HTTP_403_FORBIDDEN)

        return Response(TokenSerializer.for_user(user).data, status=status.HTTP_200_OK)

    @staticmethod
    def _register(identity):
        """Create the account, or return None when the email is taken."""
        if User.objects.filter(email__iexact=identity.email).exists():
            return None
        username = identity.email.split('@')[0]
        try:
            with transaction.atomic():
                # Without a password, create_user stores an unusable one.
                return User.objects.create_user(
                    email=identity.email,
                    google_sub=identity.sub,
                    username=username,
                    name=(identity.name.strip() or username)[:User._meta.get_field('name').max_length],
                )
        except IntegrityError:
            # A parallel request got there first: with the same Google account, use its user.
            return User.objects.filter(google_sub=identity.sub).first()


class GoogleLinkView(APIView):
    """Link a Google account to the logged-in user, who can then log in with either."""

    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        tags=['Auth'],
        operation_id="google_link",
        request_body=GoogleTokenSerializer,
        responses={
            200: UserSerializer,
            400: ErrorResponseSerializer,
            401: ErrorResponseSerializer,
            409: openapi.Response(description="Either account is already linked to another one.", schema=ErrorResponseSerializer),
            503: ErrorResponseSerializer,
        }
    )
    def post(self, request):
        identity, error = _google_identity(request)
        if error:
            return error

        try:
            with transaction.atomic():
                user = User.objects.select_for_update().get(pk=request.user.pk)
                if user.google_sub not in (None, identity.sub):
                    return error_response(
                        ERROR_TYPES.CONSTRAINT.value, "Your account is already connected to another Google account.", status.HTTP_409_CONFLICT,
                    )
                user.google_sub = identity.sub
                user.save(update_fields=['google_sub', 'updated_at'])
        except IntegrityError:
            return error_response(
                ERROR_TYPES.CONSTRAINT.value, "This Google account is already connected to another user.", status.HTTP_409_CONFLICT,
            )

        return Response(UserSerializer(user).data, status=status.HTTP_200_OK)


class AuthView(APIView):
    """
    View for user authentication and registration.

    - GET: Returns the authenticated user's own data.
    - POST: Registers a new user (throttled, scope ``register``).
    - DELETE: Logs out by blacklisting the given refresh token.
    """

    def get_permissions(self):
        if self.request.method in ['GET', 'DELETE']:
            return [IsAuthenticated()]
        return [AllowAny()]

    def get_throttles(self):
        if self.request.method == 'POST':
            self.throttle_scope = 'register'
            return super().get_throttles()
        return []

    @swagger_auto_schema(
        tags=['Auth'],
        operation_id="session",
        responses={
            200: UserSerializer,
            401: ErrorResponseSerializer,
        }
    )
    def get(self, request):
        return Response(UserSerializer(request.user).data, status=status.HTTP_200_OK)

    @swagger_auto_schema(
        tags=['Auth'],
        operation_id="register",
        request_body=UserSerializer,
        responses={
            201: UserSerializer,
            400: ErrorResponseSerializer,
            429: ErrorResponseSerializer,
        }
    )
    def post(self, request):
        serializer = UserSerializer(data=request.data)

        if not serializer.is_valid():
            return Response(ErrorResponseSerializer.from_serializer_errors(serializer).data, status=status.HTTP_400_BAD_REQUEST)

        try:
            with transaction.atomic():
                serializer.save()
        except IntegrityError:
            logger.warning("Registration failed with an integrity error", exc_info=True)
            return error_response(ERROR_TYPES.CONSTRAINT.value, "An account with these details already exists.")

        return Response(serializer.data, status=status.HTTP_201_CREATED)

    @swagger_auto_schema(
        tags=['Auth'],
        operation_id="logout",
        request_body=LogoutSerializer,
        responses={
            204: openapi.Response(description="Logout successful"),
            400: ErrorResponseSerializer,
        }
    )
    def delete(self, request):
        serializer = LogoutSerializer(data=request.data)

        if not serializer.is_valid():
            return Response(ErrorResponseSerializer.from_serializer_errors(serializer).data, status=status.HTTP_400_BAD_REQUEST)

        try:
            refresh_token = RefreshToken(serializer.validated_data['refresh'])
            if str(refresh_token.get(settings.SIMPLE_JWT['USER_ID_CLAIM'])) != str(request.user.id):
                return error_response(ERROR_TYPES.ARGS.value, "Refresh token does not belong to this user.")
            refresh_token.blacklist()
        except TokenError as e:
            # An invalid / expired / already blacklisted token is a client error.
            return error_response(ERROR_TYPES.ARGS.value, str(e))

        return Response(status=status.HTTP_204_NO_CONTENT)


class CustomTokenRefreshView(TokenRefreshView):
    """Refresh endpoint returning the same token shape as login."""

    serializer_class = TokenRefreshSerializer

    def post(self, request, *args, **kwargs):
        response = super().post(request, *args, **kwargs)

        access_token_expires = timezone.now() + settings.SIMPLE_JWT['ACCESS_TOKEN_LIFETIME']
        refresh_token_expires = timezone.now() + settings.SIMPLE_JWT['REFRESH_TOKEN_LIFETIME']

        response.data = {
            'refresh_token': str(response.data['refresh']),
            'refresh_token_expires': refresh_token_expires.isoformat(),
            'access_token': str(response.data['access']),
            'access_token_expires': access_token_expires.isoformat()
        }

        return response


###
#   User
##


class UserListView(APIView):

    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        tags=['User'],
        operation_summary="Retrieve a paginated list of users",
        operation_description="Search app users by name or username. Staff and admin accounts are never listed.",
        manual_parameters=[
            openapi.Parameter(
                'string',
                openapi.IN_QUERY,
                description="Text to search for in the user's name or username.",
                type=openapi.TYPE_STRING,
                default=""
            ),
            *PAGINATION_PARAMETERS,
        ],
        responses={
            200: openapi.Response(description='A paginated list of users.', schema=ListResponseSerializer),
            400: openapi.Response(description='Invalid pagination parameters.', schema=ErrorResponseSerializer),
        }
    )
    def get(self, request):
        string_to_search = request.query_params.get('string', '')

        query = _visible_users().order_by('created_at')

        if string_to_search:
            query = query.filter(
                Q(name__icontains=string_to_search) |
                Q(username__icontains=string_to_search)
            )

        return paginated_response(request, query, UserSimpleSerializer)


class UserView(APIView):
    """
    API endpoint for user operations.

    Supports GET, DELETE, and PATCH methods.
    Requires JWT authentication.
    """

    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        tags=['User'],
        operation_summary="Retrieve a user profile",
        operation_description=(
            "Retrieve a user's profile by ID or username. The full profile (email, health data) "
            "is only returned for the authenticated user; other users get the public profile."
        ),
        manual_parameters=[
            openapi.Parameter('id', openapi.IN_QUERY, description="User ID", type=openapi.TYPE_INTEGER),
            openapi.Parameter('username', openapi.IN_QUERY, description="Username", type=openapi.TYPE_STRING),
        ],
        responses={
            200: openapi.Response(description='Successful operation', schema=UserSimpleSerializer),
            400: openapi.Response(description='Bad request', schema=ErrorResponseSerializer),
            404: openapi.Response(description='User not found', schema=ErrorResponseSerializer),
        }
    )
    def get(self, request):
        username = request.query_params.get('username')
        user_id, error = _int_param(request, 'id', required=False)
        if error:
            return error

        if user_id is not None:
            user = get_object_or_404(User, id=user_id, is_active=True)
        elif username:
            user = User.objects.filter(username=username, is_active=True).first()
            if user is None:
                return error_response(ERROR_TYPES.MISSING_MODEL.value, "User couldn't be found by this username.", status.HTTP_404_NOT_FOUND)
        else:
            return error_response(ERROR_TYPES.ARGS.value, "Missing arguments.")

        if user == request.user:
            return Response(UserSerializer(user).data, status=status.HTTP_200_OK)
        return Response(UserSimpleSerializer(user).data, status=status.HTTP_200_OK)

    @swagger_auto_schema(
        tags=['User'],
        operation_summary="Patch authenticated user",
        operation_description="Patch the authenticated user's profile",
        request_body=UserPatchSerializer,
        responses={
            status.HTTP_200_OK: openapi.Response(description='User profile updated successfully', schema=UserSerializer),
            status.HTTP_400_BAD_REQUEST: openapi.Response(description='Error updating user profile', schema=ErrorResponseSerializer),
        }
    )
    def patch(self, request):
        user = request.user

        serializer = UserPatchSerializer(data=request.data, partial=True)

        if not serializer.is_valid():
            return Response(ErrorResponseSerializer.from_serializer_errors(serializer).data, status=status.HTTP_400_BAD_REQUEST)

        validated_data = dict(serializer.validated_data)
        old_password = validated_data.pop('old_password', None)

        if 'password' in validated_data:
            if not user.check_password(old_password or ''):
                return error_response("validation", "Old password is incorrect.")
            user.set_password(validated_data.pop('password'))

        for key, value in validated_data.items():
            setattr(user, key, value)

        try:
            with transaction.atomic():
                user.save()
        except IntegrityError:
            logger.warning("User update failed with an integrity error", exc_info=True)
            return error_response(ERROR_TYPES.CONSTRAINT.value, "Error updating user.")

        return Response(UserSerializer(user).data, status=status.HTTP_200_OK)

    @swagger_auto_schema(
        tags=['User'],
        operation_summary="Delete authenticated user",
        operation_description="Delete the authenticated user and revoke all of their refresh tokens.",
        responses={
            status.HTTP_204_NO_CONTENT: openapi.Response(description='User deleted successfully'),
        }
    )
    def delete(self, request):
        user = request.user

        with transaction.atomic():
            # Revoke every refresh token the user still has before the account goes.
            for token in OutstandingToken.objects.filter(user=user):
                BlacklistedToken.objects.get_or_create(token=token)
            user.delete()

        return Response(status=status.HTTP_204_NO_CONTENT)


###
#   Follows
##

class FollowView(APIView):

    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        tags=['Follow'],
        operation_summary="Follow or send a follow request to a user",
        operation_description=(
            "Follow a user or send a follow request based on the target user's profile type. "
            "If the target user's profile is private, a follow request is sent. Otherwise "
            "the user is followed immediately. Cannot follow oneself."
        ),
        manual_parameters=[
            openapi.Parameter('user_id', openapi.IN_QUERY, description="The ID of the user to be followed.", type=openapi.TYPE_INTEGER, required=True),
        ],
        responses={
            200: openapi.Response(description='Follow request sent (private profile).', schema=SuccessResponseSerializer),
            201: openapi.Response(description='User followed (public profile).'),
            400: openapi.Response(description='Bad request or logical error.', schema=ErrorResponseSerializer),
            404: openapi.Response(description='User not found.', schema=ErrorResponseSerializer),
        }
    )
    def post(self, request):
        user = request.user

        target_id, error = _int_param(request, 'user_id')
        if error:
            return error

        if target_id == user.id:
            return error_response(ERROR_TYPES.LOGICAL.value, "User can't follow himself...")

        target = get_object_or_404(User, id=target_id, is_active=True)

        if Follow.objects.filter(follower=user, followed=target).exists():
            return error_response(ERROR_TYPES.LOGICAL.value, "User already follows this account.")

        if target.profile_type == User.ProfileType.PRIVATE:
            _, created = FollowRequest.objects.get_or_create(follower=user, followed=target)
            if not created:
                return error_response(ERROR_TYPES.LOGICAL.value, "A follow request was already sent to this account.")
            return Response(SuccessResponseSerializer.from_string(RESPONSE_CODES.REQUEST_SENT.value).data, status=status.HTTP_200_OK)

        Follow.objects.get_or_create(follower=user, followed=target)
        return Response(status=status.HTTP_201_CREATED)

    @swagger_auto_schema(
        tags=['Follow'],
        operation_summary="Unfollow a user, or remove a follower",
        operation_description=(
            "Give `user_follow_id` to stop following that user, or `user_follower_id` to remove "
            "that user from your followers. Exactly one parameter must be supplied."
        ),
        manual_parameters=[
            openapi.Parameter('user_follow_id', openapi.IN_QUERY, description="The ID of the user to unfollow.", type=openapi.TYPE_INTEGER),
            openapi.Parameter('user_follower_id', openapi.IN_QUERY, description="The ID of the follower to remove.", type=openapi.TYPE_INTEGER),
        ],
        responses={
            200: openapi.Response(description='The id of the removed follow.', schema=IdResponseSerializer),
            400: openapi.Response(description='Missing or conflicting parameters.', schema=ErrorResponseSerializer),
            404: openapi.Response(description='Follow not found.', schema=ErrorResponseSerializer),
        }
    )
    def delete(self, request):
        user = request.user

        user_follow_id, error = _int_param(request, 'user_follow_id', required=False)
        if error:
            return error
        user_follower_id, error = _int_param(request, 'user_follower_id', required=False)
        if error:
            return error

        if user_follow_id is None and user_follower_id is None:
            return error_response(ERROR_TYPES.ARGS.value, "Missing arguments...")
        if user_follow_id is not None and user_follower_id is not None:
            return error_response(ERROR_TYPES.ARGS.value, "Only one param can be supplied...")

        if user_follow_id is not None:
            follow = get_object_or_404(Follow, follower=user, followed_id=user_follow_id)
        else:
            follow = get_object_or_404(Follow, follower_id=user_follower_id, followed=user)

        id_removed = follow.id
        follow.delete()

        return Response(IdResponseSerializer.build_(id=id_removed).data, status=status.HTTP_200_OK)


class _SocialListView(APIView):
    """Shared implementation of the followers / follows lists."""

    permission_classes = [IsAuthenticated]

    def base_query(self, owner):
        raise NotImplementedError

    def get(self, request):
        search_string = request.query_params.get('search_string')
        user_id, error = _int_param(request, 'user_id', required=False)
        if error:
            return error

        owner = request.user if user_id is None else get_object_or_404(User, id=user_id, is_active=True)

        if not _can_see_social_graph(request.user, owner):
            return error_response(ERROR_TYPES.PERMISSION.value, "This profile is private.", status.HTTP_403_FORBIDDEN)

        query = self.base_query(owner).filter(is_active=True).order_by('id')
        if search_string:
            query = query.filter(Q(name__icontains=search_string) | Q(username__icontains=search_string))

        return paginated_response(request, query, UserSimpleSerializer)


SOCIAL_LIST_PARAMETERS = [
    openapi.Parameter('user_id', openapi.IN_QUERY, description="Whose list to show (default: the authenticated user).", type=openapi.TYPE_INTEGER),
    openapi.Parameter('search_string', openapi.IN_QUERY, description="Filter by name or username.", type=openapi.TYPE_STRING),
    *PAGINATION_PARAMETERS,
]


class FollowersListView(_SocialListView):

    @swagger_auto_schema(
        tags=['Follow'],
        operation_summary="Retrieve a paginated list of followers",
        manual_parameters=SOCIAL_LIST_PARAMETERS,
        responses={200: ListResponseSerializer, 400: ErrorResponseSerializer, 403: ErrorResponseSerializer, 404: ErrorResponseSerializer},
    )
    def get(self, request):
        return super().get(request)

    def base_query(self, owner):
        # Users that have a Follow row pointing at ``owner``.
        return User.objects.filter(followers__followed=owner)


class FollowsListView(_SocialListView):

    @swagger_auto_schema(
        tags=['Follow'],
        operation_summary="Retrieve a paginated list of followed users",
        manual_parameters=SOCIAL_LIST_PARAMETERS,
        responses={200: ListResponseSerializer, 400: ErrorResponseSerializer, 403: ErrorResponseSerializer, 404: ErrorResponseSerializer},
    )
    def get(self, request):
        return super().get(request)

    def base_query(self, owner):
        # Users that ``owner`` follows.
        return User.objects.filter(followeds__follower=owner)


class UsersToFollowView(APIView):

    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        tags=['Follow'],
        operation_summary="Suggest users to follow",
        operation_description="Users the authenticated user doesn't follow yet; pending requests are listed first.",
        manual_parameters=[
            openapi.Parameter('search_string', openapi.IN_QUERY, description="Filter by name or username.", type=openapi.TYPE_STRING),
            *PAGINATION_PARAMETERS,
        ],
        responses={200: ListResponseSerializer, 400: ErrorResponseSerializer},
    )
    def get(self, request):
        user = request.user
        search_string = request.query_params.get('search_string')

        query = (
            _visible_users()
            .exclude(id=user.id)
            .exclude(followeds__follower=user)
            .annotate(
                request_sent=Exists(FollowRequest.objects.filter(follower=user, followed=OuterRef('pk'))),
                follower=Exists(Follow.objects.filter(follower=OuterRef('pk'), followed=user)),
            )
            .order_by('-request_sent', 'created_at')
        )

        if search_string:
            query = query.filter(Q(name__icontains=search_string) | Q(username__icontains=search_string))

        return paginated_response(request, query, UserToFollowSerializer, default_page_size=10)


##
#   Follow Request
#

class FollowRequestListView(APIView):

    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        tags=['Follow Request'],
        operation_summary="Retrieve paginated list of follow requests",
        operation_description="Follow requests received by the authenticated user.",
        manual_parameters=PAGINATION_PARAMETERS,
        responses={200: ListResponseSerializer, 400: ErrorResponseSerializer},
    )
    def get(self, request):
        user = request.user

        follow_requests = (
            FollowRequest.objects.filter(followed=user)
            .select_related('follower', 'followed')
            .annotate(
                # Whether the authenticated user has also asked to follow the requester.
                request_sent=Exists(FollowRequest.objects.filter(follower=user, followed=OuterRef('follower'))),
            )
            .order_by('created_at')
        )

        return paginated_response(request, follow_requests, FollowRequestSerializer)


class FollowRequestView(APIView):

    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        tags=['Follow Request'],
        operation_summary="Accept a follow request",
        operation_description="Accept a follow request sent to the authenticated user. The request is deleted and the follow created.",
        manual_parameters=[
            openapi.Parameter('id', openapi.IN_QUERY, description="The ID of the follow request.", type=openapi.TYPE_INTEGER, required=True),
        ],
        responses={201: openapi.Response(description='Follow created.'), 400: ErrorResponseSerializer, 404: ErrorResponseSerializer},
    )
    def post(self, request):
        user = request.user

        request_id, error = _int_param(request, 'id')
        if error:
            return error

        follow_request = get_object_or_404(FollowRequest, id=request_id, followed=user)

        with transaction.atomic():
            Follow.objects.get_or_create(follower=follow_request.follower, followed=follow_request.followed)
            follow_request.delete()

        return Response(status=status.HTTP_201_CREATED)

    @swagger_auto_schema(
        tags=['Follow Request'],
        operation_summary="Reject or cancel a follow request",
        operation_description=(
            "Give `follower_id` to reject a request sent to you, or `follow_id` to cancel a request you sent."
        ),
        manual_parameters=[
            openapi.Parameter('follower_id', openapi.IN_QUERY, description="Requester whose request to reject.", type=openapi.TYPE_INTEGER),
            openapi.Parameter('follow_id', openapi.IN_QUERY, description="User whose pending request to cancel.", type=openapi.TYPE_INTEGER),
        ],
        responses={200: IdResponseSerializer, 400: ErrorResponseSerializer, 404: ErrorResponseSerializer},
    )
    def delete(self, request):
        user = request.user

        follower_id, error = _int_param(request, 'follower_id', required=False)
        if error:
            return error
        followed_id, error = _int_param(request, 'follow_id', required=False)
        if error:
            return error

        if follower_id is not None:
            follow_request = get_object_or_404(FollowRequest, followed=user, follower_id=follower_id)
        elif followed_id is not None:
            follow_request = get_object_or_404(FollowRequest, followed_id=followed_id, follower=user)
        else:
            return error_response(ERROR_TYPES.ARGS.value, "Missing arguments...")

        id_removed = follow_request.id
        follow_request.delete()

        return Response(IdResponseSerializer.build_(id=id_removed).data, status=status.HTTP_200_OK)


###
#   Goals
##

class FitnessReportView(APIView):

    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        tags=['Goals'],
        operation_summary="Calorie and macro options for a new goal",
        operation_description=(
            "Ideal weight range, daily protein range, and for each option (plus, plus_half, maintain, "
            "minus_half, minus: gain or lose 1 or 0.5 kg a week) the daily calories and the fat and "
            "carbohydrate targets. calories is null when the option would go below a safe intake."
        ),
        responses={200: openapi.Response(description='Fitness report'), 400: ErrorResponseSerializer},
    )
    def get(self, request):
        try:
            report = fitness_report(request.user)
        except MissingBiodataError as e:
            return error_response(ERROR_TYPES.LOGICAL.value, str(e))
        return Response(report, status=status.HTTP_200_OK)


class IdealWeightView(APIView):

    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        tags=['Goals'],
        operation_summary="Get the authenticated user's BMI and ideal weight range",
        responses={200: IdealWeightSerializer, 400: ErrorResponseSerializer},
    )
    def get(self, request):
        user = request.user

        if user.weight in (None, -1) or user.height in (None, -1):
            return error_response(ERROR_TYPES.LOGICAL.value, "User does not have weight and height set.")

        bmi, ideal_weight_lower_limit, ideal_weight_upper_limit = calculate_bmi(user.weight, user.height)

        return Response(
            IdealWeightSerializer.from_params(ideal_weight_lower_limit, ideal_weight_upper_limit, bmi).data,
            status=status.HTTP_200_OK,
        )


class GoalsView(APIView):

    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(tags=['Goals'], operation_summary="Get the current goal", responses={200: GoalSerializer, 404: ErrorResponseSerializer})
    def get(self, request):
        goal = request.user.goals.filter(deleted_at=None).first()
        if goal is None:
            return error_response(ERROR_TYPES.MISSING_MODEL.value, "User doesn't have a goal.", status.HTTP_404_NOT_FOUND)

        return Response(GoalSerializer(goal).data, status=status.HTTP_200_OK)

    @swagger_auto_schema(tags=['Goals'], operation_summary="Set a new goal (replaces the current one)", request_body=GoalSerializer, responses={201: GoalSerializer, 400: ErrorResponseSerializer})
    def post(self, request):
        user = request.user

        serializer = GoalSerializer(data=request.data, context={'user': user})
        if not serializer.is_valid():
            return Response(ErrorResponseSerializer.from_serializer_errors(serializer).data, status=status.HTTP_400_BAD_REQUEST)

        with transaction.atomic():
            # A user has one current goal: soft-delete the previous one.
            for previous_goal in user.goals.filter(deleted_at=None):
                previous_goal.delete()
            goal = serializer.save()

        return Response(GoalSerializer(goal).data, status=status.HTTP_201_CREATED)

    @swagger_auto_schema(tags=['Goals'], operation_summary="Delete the current goal", responses={204: openapi.Response(description='Deleted'), 404: ErrorResponseSerializer})
    def delete(self, request):
        goal = request.user.goals.filter(deleted_at=None).first()
        if goal is None:
            return error_response(ERROR_TYPES.MISSING_MODEL.value, "User does not have a goal to delete.", status.HTTP_404_NOT_FOUND)

        goal.delete()

        return Response(status=status.HTTP_204_NO_CONTENT)
