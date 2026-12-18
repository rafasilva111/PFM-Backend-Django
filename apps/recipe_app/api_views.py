###
#       General imports
##

from django.db.models import Avg, Count, Q
from django.db.models.functions import Random
from django.shortcuts import get_object_or_404

from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from drf_yasg import openapi
from drf_yasg.utils import swagger_auto_schema

###
#       App specific imports
##

from apps.recipe_app.models import Recipe, RecipeReport, Comment, RecipeRating
from apps.user_app.models import User, Follow
from apps.recipe_app.serializers import (
    RecipeSerializer, RecipeReportSerializer, RecipeReportPatchSerializer, CommentSerializer,
    CommentPatchSerializer, RecipeBackgroundSerializer, SimpleRecipeSerializer, RecipeRatingSerializer,
)
from apps.api.serializers import ErrorResponseSerializer, ListResponseSerializer
from apps.api.constants import ERROR_TYPES
from apps.api.exceptions import error_response
from apps.api.pagination import paginated_response
from apps.recipe_app.constants import RecipeSortingTypes
from apps.common.constants import MAX_USER_NORMAL_SAVED_RECIPES, MAX_USER_PREMIUM_SAVED_RECIPES


PAGINATION_PARAMETERS = [
    openapi.Parameter('page', openapi.IN_QUERY, description="Page number (default 1).", type=openapi.TYPE_INTEGER),
    openapi.Parameter('page_size', openapi.IN_QUERY, description="Items per page (default 5, max 50).", type=openapi.TYPE_INTEGER),
]


def _id_param(name, description, required=True):
    return openapi.Parameter(name, openapi.IN_QUERY, description=description, type=openapi.TYPE_INTEGER, required=required)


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


def _visible_recipes(user):
    return Recipe.objects.visible_to(user)


def _get_visible_recipe(user, recipe_id):
    return get_object_or_404(_visible_recipes(user), id=recipe_id)


def _profile_owner(request):
    """
    Resolve the ``user_id`` whose lists are requested. Returns (owner, error).
    Private profiles are only visible to their owner and to followers.
    """
    user_id, error = _int_param(request, 'user_id', required=False)
    if error:
        return None, error
    if user_id is None or user_id == request.user.id:
        return request.user, None

    owner = get_object_or_404(User, id=user_id, is_active=True)
    if owner.profile_type == User.ProfileType.PRIVATE and not Follow.objects.filter(follower=request.user, followed=owner).exists():
        return None, error_response(ERROR_TYPES.PERMISSION.value, "This profile is private.", status.HTTP_403_FORBIDDEN)
    return owner, None


def _apply_search(query, request):
    search_string = request.query_params.get('search_string') or None
    search_tag = request.query_params.get('search_tag') or None

    if search_string:
        if search_string.isdigit():
            query = query.filter(id=int(search_string))
        else:
            query = query.filter(Q(title__icontains=search_string) | Q(tags__text__icontains=search_string))
    if search_tag:
        query = query.filter(tags__text__icontains=search_tag)
    return query.distinct()


###
#   Recipe
##

class RecipeView(APIView):

    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        tags=['Recipe'],
        operation_summary="Get a recipe by ID",
        manual_parameters=[_id_param('id', "The ID of the recipe to retrieve.")],
        responses={200: RecipeSerializer, 400: ErrorResponseSerializer, 404: ErrorResponseSerializer},
    )
    def get(self, request):
        user = request.user

        recipe_id, error = _int_param(request, 'id')
        if error:
            return error

        recipe = get_object_or_404(_visible_recipes(user).with_stats(user), id=recipe_id)

        return Response(RecipeSerializer(recipe, context={'user': user}).data, status=status.HTTP_200_OK)

    @swagger_auto_schema(
        tags=['Recipe'],
        operation_summary="Create a new recipe",
        request_body=RecipeSerializer,
        responses={201: RecipeSerializer, 400: ErrorResponseSerializer},
    )
    def post(self, request):
        serializer = RecipeSerializer(data=request.data, context={'user': request.user})

        if not serializer.is_valid():
            return Response(ErrorResponseSerializer.from_serializer_errors(serializer).data, status=status.HTTP_400_BAD_REQUEST)

        serializer.save()
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    @swagger_auto_schema(
        tags=['Recipe'],
        operation_summary="Delete one of your recipes",
        manual_parameters=[_id_param('id', "The ID of the recipe to delete.")],
        responses={204: openapi.Response(description='Deleted.'), 400: ErrorResponseSerializer, 404: ErrorResponseSerializer},
    )
    def delete(self, request):
        recipe_id, error = _int_param(request, 'id')
        if error:
            return error

        get_object_or_404(Recipe, id=recipe_id, created_by=request.user).delete()

        return Response(status=status.HTTP_204_NO_CONTENT)


class RecipeListView(APIView):

    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        tags=['Recipe'],
        operation_summary="List recipes",
        operation_description="Public recipes plus your own private ones, with optional filters and sorting.",
        manual_parameters=[
            *PAGINATION_PARAMETERS,
            openapi.Parameter('by', openapi.IN_QUERY, description="Sorting: " + ", ".join(RecipeSortingTypes.values), type=openapi.TYPE_STRING),
            _id_param('created_by', "Only recipes created by this user.", required=False),
            openapi.Parameter('search_string', openapi.IN_QUERY, description="Search in title and tags (a number searches by id).", type=openapi.TYPE_STRING),
            openapi.Parameter('search_tag', openapi.IN_QUERY, description="Filter by tag text.", type=openapi.TYPE_STRING),
            openapi.Parameter('ingredients', openapi.IN_QUERY, description="Comma-separated ingredient names that must all be present.", type=openapi.TYPE_STRING),
        ],
        responses={200: ListResponseSerializer, 400: ErrorResponseSerializer, 404: ErrorResponseSerializer},
    )
    def get(self, request):
        user = request.user

        by = request.query_params.get('by')
        ingredients = request.query_params.get('ingredients')

        if by and not RecipeSortingTypes.is_valid_choice(by):
            return error_response(ERROR_TYPES.ARGS.value, "Sorting by is not in RECIPES_SORTING_TYPE list.")

        created_by, error = _int_param(request, 'created_by', required=False)
        if error:
            return error

        query = _visible_recipes(user)

        if created_by is not None:
            # A separate variable: liked / saved flags are always for the requester.
            author = get_object_or_404(User, id=created_by)
            query = query.filter(created_by=author)
        else:
            query = query.order_by('id')

        query = _apply_search(query, request)

        if ingredients:
            ingredient_names = [name.strip() for name in ingredients.split(',') if name.strip()]
            query = query.annotate(
                matched_ingredient_count=Count(
                    'ingredients',
                    filter=Q(ingredients__ingredient__name__in=ingredient_names),
                    distinct=True
                )
            ).filter(matched_ingredient_count=len(ingredient_names))

        match by:
            case RecipeSortingTypes.DATE:
                query = query.order_by('created_at')
            case RecipeSortingTypes.RANDOM:
                query = query.annotate(random_number=Random()).order_by('random_number')
            case RecipeSortingTypes.VERIFIED:
                query = query.filter(verified=True)
            case RecipeSortingTypes.LIKES:
                query = query.annotate(liked_count=Count('users_liked', distinct=True)).order_by('-liked_count')
            case RecipeSortingTypes.SAVES:
                query = query.annotate(saved_count=Count('users_saved', distinct=True)).order_by('-saved_count')
            case RecipeSortingTypes.CLASSIFICATION:
                query = query.annotate(sort_rating=Avg('ratings__rating')).order_by('-sort_rating')

        return paginated_response(request, query.with_stats(user), SimpleRecipeSerializer, context={'user': user})


###
#   Recipe Report
##

class RecipeReportView(APIView):

    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        tags=['Recipe Report'],
        operation_summary="Get one of your recipe reports",
        manual_parameters=[_id_param('id', "The ID of the recipe report.")],
        responses={200: RecipeReportSerializer, 400: ErrorResponseSerializer, 404: ErrorResponseSerializer},
    )
    def get(self, request):
        report_id, error = _int_param(request, 'id')
        if error:
            return error

        recipe_report = get_object_or_404(RecipeReport, id=report_id, user=request.user)
        return Response(RecipeReportSerializer(recipe_report, context={'user': request.user}).data, status=status.HTTP_200_OK)

    @swagger_auto_schema(
        tags=['Recipe Report'],
        operation_summary="Report a recipe",
        manual_parameters=[_id_param('recipe_id', "The ID of the recipe to report.")],
        request_body=RecipeReportSerializer,
        responses={201: RecipeReportSerializer, 400: ErrorResponseSerializer, 404: ErrorResponseSerializer},
    )
    def post(self, request):
        user = request.user

        recipe_id, error = _int_param(request, 'recipe_id')
        if error:
            return error

        recipe = _get_visible_recipe(user, recipe_id)

        serializer = RecipeReportSerializer(data=request.data, context={'user': user, 'recipe': recipe})
        if not serializer.is_valid():
            return Response(ErrorResponseSerializer.from_serializer_errors(serializer).data, status=status.HTTP_400_BAD_REQUEST)

        serializer.save()
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    @swagger_auto_schema(
        tags=['Recipe Report'],
        operation_summary="Update one of your recipe reports",
        manual_parameters=[_id_param('id', "The ID of the recipe report to update.")],
        request_body=RecipeReportPatchSerializer,
        responses={200: RecipeReportSerializer, 400: ErrorResponseSerializer, 404: ErrorResponseSerializer},
    )
    def patch(self, request):
        report_id, error = _int_param(request, 'id')
        if error:
            return error

        recipe_report = get_object_or_404(RecipeReport, id=report_id, user=request.user)

        serializer = RecipeReportPatchSerializer(recipe_report, data=request.data, partial=True)
        if not serializer.is_valid():
            return Response(ErrorResponseSerializer.from_serializer_errors(serializer).data, status=status.HTTP_400_BAD_REQUEST)

        serializer.save()
        return Response(serializer.data, status=status.HTTP_200_OK)

    @swagger_auto_schema(
        tags=['Recipe Report'],
        operation_summary="Delete one of your recipe reports",
        manual_parameters=[_id_param('id', "The ID of the recipe report to delete.")],
        responses={204: openapi.Response(description='Deleted.'), 400: ErrorResponseSerializer, 404: ErrorResponseSerializer},
    )
    def delete(self, request):
        report_id, error = _int_param(request, 'id')
        if error:
            return error

        get_object_or_404(RecipeReport, id=report_id, user=request.user).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class RecipeReportListView(APIView):

    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        tags=['Recipe Report'],
        operation_summary="List your recipe reports",
        manual_parameters=PAGINATION_PARAMETERS,
        responses={200: ListResponseSerializer, 400: ErrorResponseSerializer},
    )
    def get(self, request):
        query = RecipeReport.objects.filter(user=request.user).select_related('user', 'recipe').order_by('-created_at')
        return paginated_response(request, query, RecipeReportSerializer, context={'user': request.user})


###
#   Recipe Rating
##

class RecipeRatingView(APIView):

    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        tags=['Recipe Rating'],
        operation_summary="Get one of your recipe ratings",
        manual_parameters=[_id_param('id', "The ID of the rating.")],
        responses={200: RecipeRatingSerializer, 400: ErrorResponseSerializer, 404: ErrorResponseSerializer},
    )
    def get(self, request):
        rating_id, error = _int_param(request, 'id')
        if error:
            return error

        recipe_rating = get_object_or_404(RecipeRating, id=rating_id, user=request.user)
        return Response(RecipeRatingSerializer(recipe_rating).data, status=status.HTTP_200_OK)

    @swagger_auto_schema(
        tags=['Recipe Rating'],
        operation_summary="Rate a recipe (rating again replaces your previous rating)",
        manual_parameters=[_id_param('id', "The ID of the recipe to rate.")],
        request_body=RecipeRatingSerializer,
        responses={201: openapi.Response(description="The recipe's new average rating."), 400: ErrorResponseSerializer, 404: ErrorResponseSerializer},
    )
    def post(self, request):
        user = request.user

        recipe_id, error = _int_param(request, 'id')
        if error:
            return error

        recipe = _get_visible_recipe(user, recipe_id)

        serializer = RecipeRatingSerializer(data=request.data, context={'user': user, 'recipe': recipe})
        if not serializer.is_valid():
            return Response(ErrorResponseSerializer.from_serializer_errors(serializer).data, status=status.HTTP_400_BAD_REQUEST)

        serializer.save()
        return Response(recipe.rating, status=status.HTTP_201_CREATED)

    @swagger_auto_schema(
        tags=['Recipe Rating'],
        operation_summary="Delete your rating of a recipe",
        manual_parameters=[_id_param('id', "The ID of the rated recipe.")],
        responses={204: openapi.Response(description='Deleted.'), 400: ErrorResponseSerializer, 404: ErrorResponseSerializer},
    )
    def delete(self, request):
        recipe_id, error = _int_param(request, 'id')
        if error:
            return error

        get_object_or_404(RecipeRating, recipe_id=recipe_id, user=request.user).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class RecipeRatingListView(APIView):

    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        tags=['Recipe Rating'],
        operation_summary="List your recipe ratings",
        manual_parameters=PAGINATION_PARAMETERS,
        responses={200: ListResponseSerializer, 400: ErrorResponseSerializer},
    )
    def get(self, request):
        query = request.user.recipe_ratings.all().order_by('-created_at')
        return paginated_response(request, query, RecipeRatingSerializer)


###
#   Comments
##

class CommentView(APIView):

    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(tags=['Comment'], operation_summary="Get a comment", manual_parameters=[_id_param('id', "Comment ID.")],
                         responses={200: CommentSerializer, 400: ErrorResponseSerializer, 404: ErrorResponseSerializer})
    def get(self, request):
        comment_id, error = _int_param(request, 'id')
        if error:
            return error

        comment = get_object_or_404(
            Comment.objects.filter(recipe__in=_visible_recipes(request.user)).annotate(likes_c=Count('likes')),
            id=comment_id,
        )
        return Response(CommentSerializer(comment).data, status=status.HTTP_200_OK)

    @swagger_auto_schema(tags=['Comment'], operation_summary="Comment on a recipe", manual_parameters=[_id_param('recipe_id', "Recipe ID.")],
                         request_body=CommentSerializer, responses={201: CommentSerializer, 400: ErrorResponseSerializer, 404: ErrorResponseSerializer})
    def post(self, request):
        user = request.user

        recipe_id, error = _int_param(request, 'recipe_id')
        if error:
            return error

        recipe = _get_visible_recipe(user, recipe_id)

        serializer = CommentSerializer(data=request.data, context={'user': user, 'recipe': recipe})
        if not serializer.is_valid():
            return Response(ErrorResponseSerializer.from_serializer_errors(serializer).data, status=status.HTTP_400_BAD_REQUEST)

        serializer.save()
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    @swagger_auto_schema(tags=['Comment'], operation_summary="Edit one of your comments", manual_parameters=[_id_param('id', "Comment ID.")],
                         request_body=CommentPatchSerializer, responses={200: CommentSerializer, 400: ErrorResponseSerializer, 404: ErrorResponseSerializer})
    def patch(self, request):
        comment_id, error = _int_param(request, 'id')
        if error:
            return error

        instance = get_object_or_404(Comment, id=comment_id, user=request.user)

        serializer = CommentPatchSerializer(instance, data=request.data, partial=True)
        if not serializer.is_valid():
            return Response(ErrorResponseSerializer.from_serializer_errors(serializer).data, status=status.HTTP_400_BAD_REQUEST)

        serializer.save()
        return Response(serializer.data, status=status.HTTP_200_OK)

    @swagger_auto_schema(tags=['Comment'], operation_summary="Delete one of your comments", manual_parameters=[_id_param('id', "Comment ID.")],
                         responses={204: openapi.Response(description='Deleted.'), 400: ErrorResponseSerializer, 404: ErrorResponseSerializer})
    def delete(self, request):
        comment_id, error = _int_param(request, 'id')
        if error:
            return error

        get_object_or_404(Comment, id=comment_id, user=request.user).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class CommentListView(APIView):

    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        tags=['Comment'],
        operation_summary="List comments",
        manual_parameters=[
            _id_param('recipe_id', "Only comments on this recipe.", required=False),
            _id_param('client_id', "Only comments written by this user.", required=False),
            *PAGINATION_PARAMETERS,
        ],
        responses={200: ListResponseSerializer, 400: ErrorResponseSerializer},
    )
    def get(self, request):
        recipe_id, error = _int_param(request, 'recipe_id', required=False)
        if error:
            return error
        client_id, error = _int_param(request, 'client_id', required=False)
        if error:
            return error

        query = (
            Comment.objects.filter(recipe__in=_visible_recipes(request.user))
            .select_related('user', 'recipe', 'recipe__created_by')
            .prefetch_related('recipe__tags')
            .annotate(likes_c=Count('likes'))
            .order_by("-created_at")
        )
        if recipe_id is not None:
            query = query.filter(recipe_id=recipe_id)
        if client_id is not None:
            query = query.filter(user_id=client_id)

        return paginated_response(request, query, CommentSerializer)


class CommentLikeView(APIView):

    permission_classes = [IsAuthenticated]

    def _comment(self, request):
        comment_id, error = _int_param(request, 'id')
        if error:
            return None, error
        return get_object_or_404(Comment.objects.filter(recipe__in=_visible_recipes(request.user)), id=comment_id), None

    @swagger_auto_schema(tags=['Comment'], operation_summary="Like a comment", manual_parameters=[_id_param('id', "Comment ID.")],
                         responses={201: CommentSerializer, 400: ErrorResponseSerializer, 404: ErrorResponseSerializer})
    def post(self, request):
        instance, error = self._comment(request)
        if error:
            return error

        instance.likes.add(request.user)
        return Response(CommentSerializer(instance).data, status=status.HTTP_201_CREATED)

    @swagger_auto_schema(tags=['Comment'], operation_summary="Remove your like from a comment", manual_parameters=[_id_param('id', "Comment ID.")],
                         responses={200: CommentSerializer, 400: ErrorResponseSerializer, 404: ErrorResponseSerializer})
    def delete(self, request):
        instance, error = self._comment(request)
        if error:
            return error

        instance.likes.remove(request.user)
        return Response(CommentSerializer(instance).data, status=status.HTTP_200_OK)


###
#   Likes, saves, created
##

USER_LIST_PARAMETERS = [
    _id_param('user_id', "Whose list to show (default: the authenticated user). Private profiles: followers only.", required=False),
    openapi.Parameter('search_string', openapi.IN_QUERY, description="Search in title and tags.", type=openapi.TYPE_STRING),
    openapi.Parameter('search_tag', openapi.IN_QUERY, description="Filter by tag text.", type=openapi.TYPE_STRING),
    *PAGINATION_PARAMETERS,
]


class RecipesLikedView(APIView):

    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(tags=['Recipe Like'], operation_summary="List liked recipes", manual_parameters=USER_LIST_PARAMETERS,
                         responses={200: ListResponseSerializer, 400: ErrorResponseSerializer, 403: ErrorResponseSerializer, 404: ErrorResponseSerializer})
    def get(self, request):
        user = request.user

        owner, error = _profile_owner(request)
        if error:
            return error

        query = _apply_search(_visible_recipes(user).filter(users_liked=owner), request)

        return paginated_response(request, query.with_stats(user), SimpleRecipeSerializer, context={'user': user})

    @swagger_auto_schema(tags=['Recipe Like'], operation_summary="Like a recipe", manual_parameters=[_id_param('id', "Recipe ID.")],
                         responses={201: RecipeSerializer, 400: ErrorResponseSerializer, 404: ErrorResponseSerializer})
    def post(self, request):
        user = request.user

        recipe_id, error = _int_param(request, 'id')
        if error:
            return error

        instance = _get_visible_recipe(user, recipe_id)
        instance.users_liked.add(user)

        instance = Recipe.objects.with_stats(user).get(pk=instance.pk)
        return Response(RecipeSerializer(instance, context={'user': user}).data, status=status.HTTP_201_CREATED)

    @swagger_auto_schema(tags=['Recipe Like'], operation_summary="Unlike a recipe", manual_parameters=[_id_param('id', "Recipe ID.")],
                         responses={200: RecipeSerializer, 400: ErrorResponseSerializer, 404: ErrorResponseSerializer})
    def delete(self, request):
        user = request.user

        recipe_id, error = _int_param(request, 'id')
        if error:
            return error

        instance = get_object_or_404(Recipe, id=recipe_id)
        instance.users_liked.remove(user)

        instance = Recipe.objects.with_stats(user).get(pk=instance.pk)
        return Response(RecipeSerializer(instance, context={'user': user}).data, status=status.HTTP_200_OK)


class RecipesSavedView(APIView):

    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(tags=['Recipe Save'], operation_summary="List saved recipes", manual_parameters=USER_LIST_PARAMETERS,
                         responses={200: ListResponseSerializer, 400: ErrorResponseSerializer, 403: ErrorResponseSerializer, 404: ErrorResponseSerializer})
    def get(self, request):
        user = request.user

        owner, error = _profile_owner(request)
        if error:
            return error

        query = _apply_search(_visible_recipes(user).filter(users_saved=owner), request)

        return paginated_response(request, query.with_stats(user), SimpleRecipeSerializer, context={'user': user})

    @swagger_auto_schema(tags=['Recipe Save'], operation_summary="Save a recipe", manual_parameters=[_id_param('id', "Recipe ID.")],
                         responses={201: RecipeSerializer, 400: ErrorResponseSerializer, 404: ErrorResponseSerializer})
    def post(self, request):
        user = request.user

        recipe_id, error = _int_param(request, 'id')
        if error:
            return error

        limit = MAX_USER_PREMIUM_SAVED_RECIPES if user.type == User.UserType.PREMIUM else MAX_USER_NORMAL_SAVED_RECIPES
        if user.saved_recipes.count() >= limit:
            return error_response(ERROR_TYPES.RESOURCE_LIMIT.value, f"You can only save {limit} recipes.")

        instance = _get_visible_recipe(user, recipe_id)
        instance.users_saved.add(user)

        instance = Recipe.objects.with_stats(user).get(pk=instance.pk)
        return Response(RecipeSerializer(instance, context={'user': user}).data, status=status.HTTP_201_CREATED)

    @swagger_auto_schema(tags=['Recipe Save'], operation_summary="Unsave a recipe", manual_parameters=[_id_param('id', "Recipe ID.")],
                         responses={200: RecipeSerializer, 400: ErrorResponseSerializer, 404: ErrorResponseSerializer})
    def delete(self, request):
        user = request.user

        recipe_id, error = _int_param(request, 'id')
        if error:
            return error

        instance = get_object_or_404(Recipe, id=recipe_id)
        instance.users_saved.remove(user)

        instance = Recipe.objects.with_stats(user).get(pk=instance.pk)
        return Response(RecipeSerializer(instance, context={'user': user}).data, status=status.HTTP_200_OK)


class RecipesCreatedView(APIView):

    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(tags=['Recipe Creates'], operation_summary="List recipes created by a user", manual_parameters=USER_LIST_PARAMETERS,
                         responses={200: ListResponseSerializer, 400: ErrorResponseSerializer, 403: ErrorResponseSerializer, 404: ErrorResponseSerializer})
    def get(self, request):
        user = request.user

        owner, error = _profile_owner(request)
        if error:
            return error

        query = _apply_search(_visible_recipes(user).filter(created_by=owner), request)
        query = query.with_stats(user).prefetch_related('preparation', 'ingredients__ingredient').select_related('nutrition_information')

        return paginated_response(request, query, RecipeSerializer, context={'user': user})


class RecipeBackgroundView(APIView):

    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(tags=['Recipe'], operation_summary="Your created and saved recipes (for offline use)", responses={200: RecipeBackgroundSerializer})
    def get(self, request):
        user = request.user
        return Response(RecipeBackgroundSerializer(user, context={'user': user}).data, status=status.HTTP_200_OK)
