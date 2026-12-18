from rest_framework import serializers
from .models import Recipe, RecipeRating, Tag, Ingredient, IngredientQuantity, Comment, RecipeReport,NutritionInformation,Preparation
from apps.user_app.serializers import UserSimpleSerializer
from apps.user_app.models import User

###
#   Recipe 
##

class NutritionInformationSerializer(serializers.ModelSerializer):
    class Meta:
        model = NutritionInformation
        fields = '__all__'
        
class PreparationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Preparation
        fields = ['id', 'step', 'description']
        

class TagSerializer(serializers.ModelSerializer):
    class Meta:
        model = Tag
        fields = ['id', 'text']
        
class IngredientSerializer(serializers.ModelSerializer):
    class Meta:
        model = Ingredient
        fields = ['id','name']

class IngredientQuantitySerializer(serializers.ModelSerializer):
    
    ingredient = IngredientSerializer()
    
    class Meta:
        model = IngredientQuantity
        fields = ['id', 'quantity_original', 'quantity_normalized', 'units_normalized', 'extra_quantity', 'extra_units', 'ingredient']


class RecipeSerializer(serializers.ModelSerializer):

    nutrition_information = NutritionInformationSerializer(required = False)
    created_by = UserSimpleSerializer(required = False)
    preparation = PreparationSerializer(many = True,required = False)
    ingredients = IngredientQuantitySerializer(many = True,required = False)
    tags = TagSerializer(many = True,required = False)
    
    liked = serializers.SerializerMethodField()
    saved = serializers.SerializerMethodField()
    rated = serializers.SerializerMethodField()
    
    
    
    class Meta:
        model = Recipe
        fields = ['id','title','description','image', 'video_link','verified','difficulty',\
            'portion_lower', 'portion_upper', 'portion_units', 'ingredients','tags',\
            'preparation','time','likes','saves','views','nutrition_information',\
            'rating','source_link','created_at', 'updated_at','saved','liked','rated',\
            'created_by']  # Include all fields
        
        read_only_fields = ['id', 'created_at', 'updated_at','created_by','ingredients','preparation','tags','nutrition_information','saved','liked','rated']
        
        
    def create(self, validated_data):
        # Create is prepared to load full model
        # adding Recipe's created_by User by context
        
        preparation_data = validated_data.pop('preparation')
        ingredients_data = validated_data.pop('ingredients')
        tags_data = validated_data.pop('tags')
        
        # Create the NutritionInformation instance
        nutrition_information = NutritionInformation.objects.create(**validated_data.pop('nutrition_information'))
        
        # Create the Recipe instance
        recipe_instance = Recipe.objects.create(
            created_by = self.context['user'],
            nutrition_information=nutrition_information,
            **validated_data
            )
        
        # Create Preparation instances and link them to the Recipe
        for prep_data in preparation_data:
            Preparation.objects.create(recipe=recipe_instance, **prep_data)
        
        # Create IngredientQuantity instances and link them to the Recipe
        for ing_data in ingredients_data:
            ingredient_data = ing_data.pop('ingredient')
            ingredient_intance, created = Ingredient.objects.get_or_create(**ingredient_data)
            IngredientQuantity.objects.create(recipe= recipe_instance, ingredient=ingredient_intance, **ing_data)
        
        # Create Tags instances and link them to the Recipe
        for tag_data in tags_data:
            tag_instance, created = Tag.objects.get_or_create(**tag_data)
            recipe_instance.tags.add(tag_instance)
            
        recipe_instance.save()
        return recipe_instance


    def _user(self):
        user = self.context.get('user')
        return user if user is not None and getattr(user, 'is_authenticated', False) else None

    def get_liked(self, obj):
        if hasattr(obj, 'is_liked'):
            return obj.is_liked
        user = self._user()
        return obj.users_liked.filter(id=user.id).exists() if user else None

    def get_saved(self, obj):
        if hasattr(obj, 'is_saved'):
            return obj.is_saved
        user = self._user()
        return obj.users_saved.filter(id=user.id).exists() if user else None

    def get_rated(self, obj):
        if hasattr(obj, 'user_rating'):
            return obj.user_rating
        user = self._user()
        if user:
            recipe_rating = obj.ratings.filter(user=user.id).first()
            if recipe_rating:
                return recipe_rating.rating
        return None


class SimpleRecipeSerializer(RecipeSerializer):
    
    class Meta:
        model = Recipe
        fields = ['id','title','description','image','verified','difficulty','tags','portion_lower','portion_upper','portion_units','time','likes','saves','views','rating','source_rating','created_at','updated_at','created_by','saved','liked'] 
    


    
class RecipePatchSerializer(RecipeSerializer):
    
    class Meta:
        model = Recipe
        fields = '__all__'
        read_only_fields = ['id', 'created_at', 'updated_at','created_by','ingredients','preparation','tags','nutrition_information','views','likes']
        
        extra_kwargs = {
            'id': {'required': False},
            'title': {'required': False},
            'description': {'required': False},
            'img_source': {'required': False},
            'verified': {'required': False},
            'difficulty': {'required': False},
            'ingredients': {'required': False},
            'tags': {'required': False},
            'portion': {'required': False},
            'preparation': {'required': False},
            'time': {'required': False},
            'likes': {'required': False},
            'views': {'required': False},
            'nutrition_information': {'required': False},
            'rating': {'required': False},
            'source_rating': {'required': False},
            'source_link': {'required': False},
            'created_by': {'required': False},
        }



###
#   Backgrounds
##

class RecipeBackgroundSerializer(serializers.ModelSerializer):
    created_recipes = serializers.SerializerMethodField()
    saved_recipes = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ['created_recipes', 'saved_recipes']

    def _serialize(self, queryset):
        user = self.context.get('user')
        queryset = queryset.with_stats(user).prefetch_related(
            'preparation', 'ingredients__ingredient'
        ).select_related('nutrition_information')
        return RecipeSerializer(queryset, many=True, context=self.context).data

    def get_created_recipes(self, obj):
        return self._serialize(obj.created_recipes.all())

    def get_saved_recipes(self, obj):
        return self._serialize(obj.saved_recipes.all())
        

###
#   Comments
##
        
class CommentSerializer(serializers.ModelSerializer):
    user = UserSimpleSerializer(read_only=True)
    recipe = SimpleRecipeSerializer(read_only=True)
    likes = serializers.SerializerMethodField()
    
    class Meta:
        model = Comment
        fields = '__all__'
        read_only_fields = ['id','user','recipe','parent_comment','likes','created_at','updated_at']
        
    def create(self, validated_data):
        
        # Create the Recipe instance
        recipe_report_instance = Comment.objects.create(
            user = self.context['user'],
            recipe = self.context['recipe'],
            **validated_data
            )

        return recipe_report_instance
    
    def get_likes(self, obj):
        if hasattr(obj, 'likes_c'):
            return obj.likes_c
        return obj.likes.count()


class CommentPatchSerializer(CommentSerializer):
    
    class Meta:
        model = Comment
        fields = '__all__'
        read_only_fields = ['id','user','recipe','created_at','updated_at']
        
        extra_kwargs = {
            'text': {'required': False},
        }

###
#   Recipe Report
##

class RecipeReportSerializer(serializers.ModelSerializer):
    
    user = UserSimpleSerializer(read_only=True)
    recipe = SimpleRecipeSerializer(read_only=True)

    class Meta:
        model = RecipeReport
        fields = '__all__'
        # Reviewing is done by staff in the dashboard, never by the reporter.
        read_only_fields = ['id','user','recipe','reviewed_by','status','created_at','updated_at']

    def create(self, validated_data):

        # Create the Recipe instance
        recipe_report_instance = RecipeReport.objects.create(
            user = self.context['user'],
            recipe = self.context['recipe'],
            **validated_data
            )

        return recipe_report_instance

class RecipeReportPatchSerializer(RecipeReportSerializer):
    
    class Meta:
        model = RecipeReport
        fields = '__all__'
        read_only_fields = ['id','user','recipe','reviewed_by','status','created_at','updated_at']

        extra_kwargs = {
            'title': {'required': False},
            'message': {'required': False},
        }
        
##
#   Recipe Rating
##

class RecipeRatingSerializer(serializers.ModelSerializer):
    
    class Meta:
        model = RecipeRating
        fields = '__all__'
        read_only_fields = ['id','user','recipe','created_at','updated_at']
        
    
        
    
    def create(self, validated_data):
        
        # Create the Recipe instance
        # One rating per user and recipe: rating again replaces the old value.
        recipe_rating_instance, _ = RecipeRating.objects.update_or_create(
            user=self.context['user'],
            recipe=self.context['recipe'],
            defaults=validated_data,
        )

        return recipe_rating_instance

    def validate_rating(self, value):
        if not (1 <= value <= 5):
            raise serializers.ValidationError("Rating must be between 1 and 5.")
        return value