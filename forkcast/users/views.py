import logging
from typing import cast

from django.http import HttpResponse
from django.contrib.auth import authenticate, login, logout
from django.http import JsonResponse
from django.middleware.csrf import get_token

from django.views.decorators.csrf import csrf_protect
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from django.db import IntegrityError, transaction
from django.db.models import Q
from .serializers import SignInSerializer, UserSerializer, SignUpSerializer, SurveySerializer
from .models import Survey, User
from django.utils import timezone


logger = logging.getLogger(__name__)


@csrf_protect
@api_view(["GET", "POST", "PUT"])
@permission_classes([IsAuthenticated])
def survey(request):
    """Read or save only the signed-in student's survey."""
    if request.method == "GET":
        saved = Survey.objects.filter(student=request.user).first()
        return Response({"survey": SurveySerializer(saved).data if saved else None})

    serializer = SurveySerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    values = {
        "dietary_restrictions": [],
        "favorite_cuisines": [],
        "allergies": [],
        "disliked_ingredients": [],
        "spice_preference": "any",
        "meal_priorities": [],
        "other_preferences": "",
        **serializer.validated_data,
        "date_taken": timezone.localdate(),
    }
    with transaction.atomic():
        if request.method == "POST":
            saved, created = Survey.objects.get_or_create(
                student=request.user, defaults=values
            )
            if not created:
                return Response(
                    {"detail": "You already have a survey. Use PUT to update it."},
                    status=status.HTTP_409_CONFLICT,
                )
        else:
            saved, created = Survey.objects.update_or_create(
                student=request.user, defaults=values
            )
    return Response(
        {"survey": SurveySerializer(saved).data},
        status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
    )

@csrf_protect
@api_view(["POST"])
@permission_classes([AllowAny])
def sign_in(request):

    serializer = SignInSerializer(data=request.data)
    if not serializer.is_valid(raise_exception=True):
        return Response(
            {
                "message": "Please check your input",
                "errors": serializer.errors,
            },
            status = status.HTTP_400_BAD_REQUEST,
        )

    user = authenticate(
        request=request,
        email=serializer.validated_data["email"],
        password=serializer.validated_data["password"],
    )

    if user is None:
        return Response(
            {"message": "Invalid email or password."},
            status=status.HTTP_401_UNAUTHORIZED,
        )

    login(request, user)

    return Response(
        {
            "message": "Signed in successfully.",
            "user": UserSerializer(user).data,
        },
        status=status.HTTP_200_OK,
    )

@csrf_protect
@api_view(["POST"])
@permission_classes([AllowAny])
def sign_out(request):
    logout(request)
    return Response(status=status.HTTP_204_NO_CONTENT) 

@api_view(["GET"])
@permission_classes([AllowAny])
def current_user(request):
    if not request.user.is_authenticated:
        return Response(
            {"message": "You are not signed in."},
            status=status.HTTP_401_UNAUTHORIZED,
        )

    return Response(UserSerializer(request.user).data)

@api_view(["GET"])
@permission_classes([AllowAny])
def csrf_token(request):
    return Response({
        "csrfToken": get_token(request),
    })

@csrf_protect
@api_view(["POST"])
@permission_classes([AllowAny])
def sign_up(request):
    serializer = SignUpSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)

    validated = cast(dict, serializer.validated_data)
    email = validated["email"]
    username = validated["username"]

    try:
        with transaction.atomic():
            user = serializer.save()
    except IntegrityError:
        # The serializer normally catches duplicates. Reaching here with one is a
        # race with another sign-up, which is safe to report. Any other constraint
        # failure is our problem, so log it and return a deliberately vague message
        # rather than exposing database or schema details to the user.
        normalized_email = User.objects.normalize_email(email)
        is_duplicate = User.objects.filter(
            Q(email=normalized_email) | Q(username=username)
        ).exists()
        if is_duplicate:
            return Response(
                {"message": "An account with these details already exists."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        logger.exception("Unexpected IntegrityError while creating a user account")
        return Response(
            {"message": "Something went wrong while creating your account. Please try again later."},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )

    return Response(
        {
            "message": "Account created. You can now sign in.",
            "user": UserSerializer(user).data,
        },
        status=status.HTTP_201_CREATED,
    )
