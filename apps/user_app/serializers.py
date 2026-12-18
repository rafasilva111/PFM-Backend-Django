from rest_framework import serializers

from django.contrib.auth.hashers import make_password
from django.contrib.auth.password_validation import validate_password as django_validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone
from pytz import timezone as pytz_timezone, utc
from .models import User, Goal, FollowRequest
from .constants import USER_MAX_WEIGHT,USER_MIN_WEIGHT,USER_MIN_HEIGHT,USER_MAX_HEIGHT,STRING_USER_BIRTHDATE_PAST_ERROR,STRING_USER_BIRTHDATE_YOUNG_ERROR


def _check_password_strength(password, user=None):
    """Run Django's AUTH_PASSWORD_VALIDATORS and turn failures into a serializer error."""
    try:
        django_validate_password(password, user=user)
    except DjangoValidationError as e:
        raise serializers.ValidationError(list(e.messages))
    return password


##
#   User
#

class UserSerializer(serializers.ModelSerializer):
    """
    The authenticated user's own profile (registration and ``GET /auth``).

    Never return it for anyone else: it contains email and health data. Use
    ``UserSimpleSerializer`` for other users.
    """

    age = serializers.SerializerMethodField()
    google_linked = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            'id', 'name', 'username', 'description', 'birth_date', 'image', 'email',
            'user_portion', 'created_at', 'fmc_token', 'activity_level', 'height', 'weight',
            'age', 'profile_type', 'type', 'sex','verified','password','follows_c','followers_c',
            'google_linked',
        ]

        # Account type, verification and counters are managed by the server only.
        read_only_fields = ['id', 'verified', 'type', 'created_at', 'follows_c', 'followers_c']
        extra_kwargs = {
            'password': {'write_only': True},
            # The FCM token is set by the client but never echoed back.
            'fmc_token': {'write_only': True},
        }

    def get_age(self, obj):
        return obj.age

    def get_google_linked(self, obj):
        return obj.google_sub is not None

    def validate_password(self, value):
        return _check_password_strength(value)

    def validate_weight(self, value):
        if value and not USER_MAX_WEIGHT >= value >= USER_MIN_WEIGHT:
            raise serializers.ValidationError(f"User weight must be between {USER_MIN_WEIGHT} kg and {USER_MAX_WEIGHT} kg.")
        return value

    def validate_height(self, value):
        if value and not USER_MAX_HEIGHT >= value >= USER_MIN_HEIGHT:
            raise serializers.ValidationError(f"User height must be between {USER_MIN_HEIGHT} cm and {USER_MAX_HEIGHT} cm.")
        return value

    def validate_birth_date(self, value):
        
        # Define the Portugal timezone
        portugal_tz = pytz_timezone('Europe/Lisbon')
        
        # Convert the naive datetime to Portugal timezone if it's naive
        if value.tzinfo is None:
            value = portugal_tz.localize(value)
        
        # Convert to UTC for comparison
        value_utc = value.astimezone(utc)
        
        # Get the current time in UTC
        now_utc = timezone.now().astimezone(utc)    
        
        if value_utc > now_utc:
            raise serializers.ValidationError(STRING_USER_BIRTHDATE_PAST_ERROR)

        if not (now_utc - value).days // 365.25 >= 12:
            raise serializers.ValidationError(STRING_USER_BIRTHDATE_YOUNG_ERROR)

        return value

    def create(self, validated_data):
        if 'password' in validated_data:
            validated_data['password'] = make_password(validated_data['password'])
            
        return User.objects.create(**validated_data)

    def update(self, instance, validated_data):
        validated_data.pop('password', None)
        return super().update(instance, validated_data)

class UserSimpleSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ['id','name','description','profile_type','verified','image','type','follows_c','followers_c']

class UserPatchSerializer(UserSerializer):
    """
    Explicit allow-list of the fields a user may change on their own account.
    Account type, verification and counters are deliberately not writable.
    """
    old_password = serializers.CharField(write_only=True, required=False)

    class Meta:
        model = User
        fields = [
            'name', 'username', 'description', 'image', 'old_password', 'password', 'age', 'birth_date',
            'user_portion', 'fmc_token', 'activity_level', 'height', 'weight', 'sex', 'profile_type'
        ]
        read_only_fields = ['birth_date']
        extra_kwargs = {
            'password': {'write_only': True},
            'fmc_token': {'write_only': True},
        }

    def validate(self, data):

        #                   incoming_fields - expected_fields
        unknown_keys = set(self.initial_data.keys()) - set(self.fields.keys())
        if unknown_keys:
            raise serializers.ValidationError({key: ["This field can't be changed."] for key in unknown_keys})

        if 'password' in self.initial_data and 'old_password' not in self.initial_data:
            raise serializers.ValidationError({'old_password': ["Missing old_password, to update current password."]})

        return data

##
#   Auth
# 

##
#   Goal
#

class GoalSerializer(serializers.ModelSerializer):

    user = UserSimpleSerializer(read_only=True)

    class Meta:
        model = Goal
        fields = '__all__'
        read_only_fields = ['user', 'created_at', 'updated_at', 'deleted_at']

    def create(self, validated_data):
        return Goal.objects.create(user=self.context['user'], **validated_data)

class IdealWeightSerializer(serializers.Serializer):
    ideial_weigh_lower_limit = serializers.FloatField(required = True)
    ideial_weigh_upper_limit = serializers.FloatField(required = True)
    bmi = serializers.FloatField(required = True)
    
    
    @classmethod
    def from_params(cls, ideial_weigh_lower_limit, ideial_weigh_upper_limit,bmi):
        return cls({
            'ideial_weigh_lower_limit':ideial_weigh_lower_limit,
            'ideial_weigh_upper_limit':ideial_weigh_upper_limit,
            'bmi': bmi
        })

##
#   Follows
#

class UserToFollowSerializer(serializers.Serializer):
    follower = serializers.BooleanField(default = False)
    request_sent = serializers.BooleanField(default = False)
    user = UserSimpleSerializer(required = True)
    
    def to_representation(self, instance):
        # ``instance`` is a User annotated with request_sent / follower
        representation = super().to_representation({
            'user': instance,  
            'request_sent': instance.request_sent,
            'follower': instance.follower
        })
        return representation
    
class FollowRequestSerializer(serializers.ModelSerializer):
    follower = UserSimpleSerializer(read_only=True)
    followed = UserSimpleSerializer(read_only=True)
    request_sent = serializers.BooleanField(read_only=True, default=False)

    class Meta:
        model = FollowRequest
        fields = ['id', 'follower', 'followed', 'request_sent', 'created_at']
      
