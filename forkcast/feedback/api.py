from decimal import Decimal

from django.db import transaction
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.exceptions import PermissionDenied
from dining.models import Dish
from dining.catalog import display_name, halls_for_dishes
from .models import Review, DishSuggestion, DishComparedToAverage, SuggestionVote


class ReviewInput(serializers.Serializer):
    dish = serializers.PrimaryKeyRelatedField(queryset=Dish.objects.all())
    score = serializers.DecimalField(max_digits=2, decimal_places=1, min_value=Decimal('0.5'), max_value=Decimal('5'))
    comment = serializers.CharField(max_length=4000, allow_blank=True, required=False, default='')
    media_url = serializers.URLField(max_length=2000, allow_blank=True, required=False, default='')

    def validate_score(self, score):
        if (score * 10) % 5:
            raise serializers.ValidationError('Use half-star steps: 0.5, 1.0, … 5.0.')
        return score

    def validate(self, values):
        if values.get('media_url') and not values['media_url'].startswith(('https://', 'http://')):
            raise serializers.ValidationError('Use an HTTP or HTTPS attachment URL.')
        return values


class SuggestionInput(serializers.Serializer):
    content = serializers.CharField(max_length=2000)


def review_data(review, user, halls=None):
    halls = halls if halls is not None else halls_for_dishes([review.dish])
    return {'id': review.pk, 'dish': review.dish_id, 'dish_name': display_name(review.dish, halls[review.dish_id]),
            'author': review.student.username, 'score': review.score, 'comment': review.comment,
            'media_url': review.media_url, 'created_at': review.created_at,
            'is_owner': user.is_authenticated and review.student_id == user.pk}


@api_view(['GET', 'POST'])
@permission_classes([AllowAny])
def reviews(request):
    if request.method == 'GET':
        qs = Review.objects.select_related('student', 'dish').order_by('-updated_at')
        if request.query_params.get('dish'):
            field = serializers.IntegerField(min_value=1)
            qs = qs.filter(dish_id=field.run_validation(request.query_params['dish']))
        if request.query_params.get('mine'):
            if not request.user.is_authenticated:
                raise PermissionDenied('Sign in to see your ratings.')
            qs = qs.filter(student=request.user)
        rows = list(qs[:100])
        halls = halls_for_dishes([review.dish for review in rows])
        return Response({'reviews': [review_data(r, request.user, halls) for r in rows]})
    if not request.user.is_authenticated:
        raise PermissionDenied('Sign in to leave a review.')
    serializer = ReviewInput(data=request.data)
    serializer.is_valid(raise_exception=True)
    values = dict(serializer.validated_data)
    dish = values.pop('dish')
    review, created = Review.objects.update_or_create(student=request.user, dish=dish, defaults=values)
    return Response(review_data(review, request.user), status=201 if created else 200)


@api_view(['DELETE'])
@permission_classes([IsAuthenticated])
def delete_review(request, pk):
    review = get_object_or_404(Review, pk=pk, student=request.user)
    review.delete()
    return Response(status=204)


def trend_data(dish, user):
    today = timezone.localdate()
    votes = dish.trend_votes.filter(vote_date=today)
    counts = votes.aggregate(
        better=Count('pk', filter=Q(value=1)),
        average=Count('pk', filter=Q(value=0)),
        worse=Count('pk', filter=Q(value=-1)),
    )
    my_vote = votes.filter(student=user).values_list('value', flat=True).first() if user.is_authenticated else None
    return {'date': today, 'better': counts['better'], 'average': counts['average'],
            'worse': counts['worse'], 'my_vote': my_vote}


@api_view(['POST', 'DELETE'])
@permission_classes([IsAuthenticated])
def trend_vote(request, pk):
    dish = get_object_or_404(Dish, pk=pk)
    today = timezone.localdate()
    if request.method == 'DELETE':
        DishComparedToAverage.objects.filter(student=request.user, dish=dish, vote_date=today).delete()
        return Response(trend_data(dish, request.user))
    field = serializers.ChoiceField(choices=[-1, 0, 1])
    value = int(field.run_validation(request.data.get('value')))
    DishComparedToAverage.objects.update_or_create(
        student=request.user, dish=dish, vote_date=today, defaults={'value': value})
    return Response(trend_data(dish, request.user))


def suggestion_data(suggestion, user):
    votes = list(suggestion.votes.all())
    return {'id': suggestion.pk, 'content': suggestion.content, 'author': suggestion.student.username,
            'created_at': suggestion.created_at, 'score': sum(v.value for v in votes),
            'my_vote': next((v.value for v in votes if user.is_authenticated and v.student_id == user.pk), 0),
            'is_owner': user.is_authenticated and suggestion.student_id == user.pk}


@api_view(['GET', 'POST'])
@permission_classes([AllowAny])
def suggestions(request):
    if request.method == 'GET':
        qs = DishSuggestion.objects.select_related('student').prefetch_related('votes').order_by('-created_at')[:100]
        return Response({'suggestions': [suggestion_data(s, request.user) for s in qs]})
    if not request.user.is_authenticated:
        raise PermissionDenied('Sign in to suggest a dish.')
    serializer = SuggestionInput(data=request.data)
    serializer.is_valid(raise_exception=True)
    saved = DishSuggestion.objects.create(student=request.user, **serializer.validated_data)
    return Response(suggestion_data(saved, request.user), status=201)


@api_view(['PUT', 'DELETE'])
@permission_classes([IsAuthenticated])
def suggestion_detail(request, pk):
    suggestion = get_object_or_404(DishSuggestion, pk=pk, student=request.user)
    if request.method == 'DELETE':
        suggestion.delete()
        return Response(status=204)
    serializer = SuggestionInput(data=request.data)
    serializer.is_valid(raise_exception=True)
    suggestion.content = serializer.validated_data['content']
    suggestion.save(update_fields=['content'])
    return Response(suggestion_data(suggestion, request.user))


@api_view(['PUT'])
@permission_classes([IsAuthenticated])
def vote(request, pk):
    suggestion = get_object_or_404(DishSuggestion, pk=pk)
    field = serializers.ChoiceField(choices=[-1, 0, 1])
    value = int(field.run_validation(request.data.get('value')))
    with transaction.atomic():
        if value == 0:
            SuggestionVote.objects.filter(student=request.user, suggestion=suggestion).delete()
        else:
            SuggestionVote.objects.update_or_create(student=request.user, suggestion=suggestion, defaults={'value': value})
    return Response(suggestion_data(suggestion, request.user))
