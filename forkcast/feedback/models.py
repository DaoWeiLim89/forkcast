from django.conf import settings
from django.db import models
from django.db.models import Q


class Review(models.Model):
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    dish = models.ForeignKey('dining.Dish', on_delete=models.CASCADE, related_name='reviews')
    score = models.PositiveSmallIntegerField(null=True, blank=True)
    content = models.TextField(blank=True)
    media_url = models.URLField(max_length=2000, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['student', 'dish'], name='one_review_per_student_dish'),
            models.CheckConstraint(condition=Q(score__isnull=True) | Q(score__gte=1, score__lte=5), name='review_score_1_to_5'),
            models.CheckConstraint(condition=Q(score__isnull=False) | ~Q(content=''), name='review_has_score_or_comment'),
        ]


class DishSuggestion(models.Model):
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    content = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)


class SuggestionVote(models.Model):
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    suggestion = models.ForeignKey(DishSuggestion, on_delete=models.CASCADE, related_name='votes')
    value = models.SmallIntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['student', 'suggestion'], name='one_vote_per_student_suggestion'),
            models.CheckConstraint(condition=Q(value__in=[-1, 1]), name='vote_positive_or_negative'),
        ]
