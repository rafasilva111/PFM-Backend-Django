from rest_framework import serializers
from apps.shopping_app.models import ShoppingList, ShoppingIngredient
from apps.recipe_app.serializers import IngredientSerializer
from apps.ingredient_app.serializers import IngredientSerializer as ShoppingIngredientSerializer
from apps.recipe_app.models import Ingredient

##
#   Contants
#

from apps.common.quotas import enforce_quota, SHOPPING_LISTS, GROUP_SHOPPING_LISTS


def _check_owner_context(user, group):
    """Exactly one of user / group must own a shopping list."""
    if not (user or group):
        raise serializers.ValidationError("User or Group in context is required.")


def _enforce_active_list_quota(user, group, exclude_id=None):
    if group is not None:
        lists = group.shopping_lists.filter(archived=False)
        kind = GROUP_SHOPPING_LISTS
    else:
        lists = user.shopping_lists.filter(archived=False, group__isnull=True)
        kind = SHOPPING_LISTS
    if exclude_id is not None:
        lists = lists.exclude(id=exclude_id)
    enforce_quota(user, kind, lists.count(), field="archived")


class ShoppingIngredientSerializer(serializers.ModelSerializer):
    
    ingredient = IngredientSerializer()
    ingredient_matched = ShoppingIngredientSerializer()
    
    class Meta:
        model = ShoppingIngredient
        fields = '__all__'
        read_only_fields = ['id','name']


class ShoppingListSerializer(serializers.ModelSerializer):
    shopping_ingredients = ShoppingIngredientSerializer(many=True)
    
    class Meta:
        model = ShoppingList
        fields = '__all__'
        read_only_fields = ['id', 'user','group']   
    
    def create(self, validated_data):
        
        # Get context instances
        user = self.context.get('user')
        group =  self.context.get('group')
        
        _check_owner_context(user, group)
        _enforce_active_list_quota(user, group)

        # Extract shopping ingredients data
        shopping_ingredients_data = validated_data.pop('shopping_ingredients')

        # Create the ShoppingList instance
        if group:
            shopping_list = ShoppingList.objects.create(group=group, **validated_data)
        else:
            shopping_list = ShoppingList.objects.create(user=user, **validated_data)
            

        # Create ShoppingIngredient instances
        for ingredient_data in shopping_ingredients_data:
            ingredient_data['shopping_list'] = shopping_list
            try:
                ingredient_instance = Ingredient.objects.get(**ingredient_data.pop('ingredient'))
            except Ingredient.DoesNotExist:
                raise serializers.ValidationError("Ingredient does not exist.")
            ingredient_data['ingredient'] = ingredient_instance
            ShoppingIngredient.objects.create(**ingredient_data)

        
        
        return shopping_list

    
class ShoppingIngredientPatchSerializer(ShoppingIngredientSerializer):
    
    class Meta:
        model = ShoppingIngredient
        fields = '__all__'
        read_only_fields = ['id','ingredient', 'shopping_list']


class ShoppingListPatchSerializer(serializers.ModelSerializer):
    shopping_ingredients = ShoppingIngredientPatchSerializer(many=True, required=False, allow_null=True)
    
    class Meta:
        model = ShoppingList
        fields = ['id', 'name', 'user', 'archived', 'shopping_ingredients']
        read_only_fields = ['id', 'user']
        
    def validate(self, data):
        
        # Enforce Premium Priveleges
        
        # Get context instances
        user = self.context.get('user')
        group =  self.context.get('group')

        _check_owner_context(user, group)

        # Call the parent class's validate method
        data = super().validate(data)

        # Un-archiving a list counts against the active-list quota.
        if "archived" in data and not data["archived"] and self.instance is not None and self.instance.archived:
            _enforce_active_list_quota(user, group, exclude_id=self.instance.id)

        return data
        
    def update(self, instance, validated_data):
        # Extract nested data
        ingredients_data = validated_data.pop('shopping_ingredients', None)
        
        # Update the main instance
        instance = super().update(instance, validated_data)
        
        # Handle nested data
        if ingredients_data:
            # Clear existing ingredients
            instance.shopping_ingredients.all().delete()

            # Create new ingredients
            for ingredient_data in ingredients_data:
                ingredient_data['shopping_list'] = instance
                
                try:
                    ingredient_instance = Ingredient.objects.get(**ingredient_data.pop('ingredient'))
                except Ingredient.DoesNotExist:
                    raise serializers.ValidationError("Ingredient does not exist.")
                
                ingredient_data['ingredient'] = ingredient_instance 
                ShoppingIngredient.objects.create( **ingredient_data)
                
        return instance
    
