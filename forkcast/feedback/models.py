from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone


class Review(models.Model):
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    dish = models.ForeignKey('dining.Dish', on_delete=models.CASCADE, related_name='reviews')
    score = models.DecimalField(max_digits=2, decimal_places=1)
    comment = models.TextField(blank=True)
    media_url = models.URLField(max_length=2000, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['student', 'dish'], name='one_review_per_student_dish'),
            models.CheckConstraint(
                condition=Q(score__in=[
                    Decimal('0.5'), Decimal('1.0'), Decimal('1.5'), Decimal('2.0'), Decimal('2.5'),
                    Decimal('3.0'), Decimal('3.5'), Decimal('4.0'), Decimal('4.5'), Decimal('5.0'),
                ]),
                name='review_score_half_star_0_5_to_5',
            ),
        ]


class DishComparedToAverage(models.Model):
    """Daily "better/about average/worse than usual" signal for a dish."""

    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    dish = models.ForeignKey('dining.Dish', on_delete=models.CASCADE, related_name='trend_votes')
    vote_date = models.DateField(default=timezone.localdate)
    value = models.SmallIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['student', 'dish', 'vote_date'], name='one_comparison_per_student_dish_day'),
            models.CheckConstraint(condition=Q(value__in=[-1, 0, 1]), name='comparison_better_average_or_worse'),
        ]


        indexes = [
            models.Index(fields=['dish', 'vote_date'], name='comparison_dish_date_idx'),
        ]

    def __str__(self):
        return f"{self.dish} {'better' if self.value == 1 else 'worse'} on {self.vote_date}"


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
