from django.contrib.auth import get_user_model
from rest_framework import serializers
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from .models import Survey


class SurveyChoiceField(serializers.CharField):
    def to_internal_value(self, data):
        if not isinstance(data, str):
            self.fail("invalid")
        return super().to_internal_value(data)


class SurveySerializer(serializers.ModelSerializer):
    dietary_restrictions = serializers.ListField(
        child=SurveyChoiceField(max_length=200), max_length=40,
        required=False, allow_empty=True,
    )
    favorite_cuisines = serializers.ListField(
        child=SurveyChoiceField(max_length=200), max_length=40,
        required=False, allow_empty=True,
    )
    other_preferences = serializers.CharField(
        max_length=4000, required=False, allow_blank=True,
    )
    allergies = serializers.ListField(
        child=serializers.ChoiceField(choices=["Dairy", "Egg", "Fish", "Shellfish", "Peanuts", "Tree Nuts", "Soy", "Wheat", "Sesame"]),
        max_length=9, required=False, allow_empty=True,
    )
    disliked_ingredients = serializers.ListField(
        child=SurveyChoiceField(max_length=100), max_length=40, required=False, allow_empty=True,
    )
    spice_preference = serializers.ChoiceField(choices=["any", "none", "mild", "medium", "hot"], required=False)
    meal_priorities = serializers.ListField(
        child=serializers.ChoiceField(choices=["taste", "protein", "vegetables", "variety", "convenience"]),
        max_length=3, required=False, allow_empty=True,
    )

    class Meta:
        model = Survey
        fields = ["date_taken", "dietary_restrictions", "favorite_cuisines", "allergies",
                  "disliked_ingredients", "spice_preference", "meal_priorities", "other_preferences"]
        read_only_fields = ["date_taken"]

class SignInSerializer(serializers.Serializer):

    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, trim_whitespace=False)


class UserSerializer(serializers.ModelSerializer):
    has_completed_survey = serializers.SerializerMethodField()

    def get_has_completed_survey(self, user):
        return hasattr(user, "survey")

    class Meta:
        model = get_user_model()
        fields = ["id", "email", "first_name", "last_name", "has_completed_survey"]
        read_only_fields = fields

User = get_user_model()

class SignUpSerializer(serializers.ModelSerializer):
    password = serializers.CharField(
        write_only=True,
        trim_whitespace=False,
    )
    class Meta:
        model = User
        fields = ["email", "username", "password"]
    
    def validate(self, attrs):
        candidate = User(
            email=attrs["email"],
            username=attrs["username"],
        )

        try:
            validate_password(attrs["password"], user=candidate)
        except DjangoValidationError as error:
            raise serializers.ValidationError({
                "password": error.messages,
            })

        return attrs

    def create(self, validated_data):
        return User.objects.create_user(**validated_data)
