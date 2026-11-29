from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Q

HALF_STEPS = [Decimal(n) / 2 for n in range(1, 11)]   # 0.5 … 5.0
SERVINGS = [Decimal(n) / 2 for n in range(1, 9)]      # 0.5 … 4.0


class Plate(models.Model):
    """The dishes one student took at one meal (one hall, date, and meal period).

    The plate's rating is also the student's rating of that meal as a whole.
    """

    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='plates')
    menu = models.ForeignKey('dining.Menu', on_delete=models.PROTECT, related_name='plates')
    caption = models.CharField(max_length=500, blank=True)
    photo = models.ImageField(upload_to='plates/%Y/%m/', blank=True)
    thumbnail = models.ImageField(upload_to='plates/%Y/%m/thumbs/', blank=True)
    rating = models.DecimalField(max_digits=2, decimal_places=1, null=True, blank=True)
    is_public = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(fields=['menu', 'is_public'], name='plate_menu_public_idx'),
            models.Index(fields=['student', '-created_at'], name='plate_student_recent_idx'),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(rating__isnull=True) | Q(rating__in=HALF_STEPS),
                                   name='plate_rating_half_star_0_5_to_5'),
        ]

    def __str__(self):
        return f'Plate {self.pk} by {self.student} ({self.menu})'


class PlateItem(models.Model):
    plate = models.ForeignKey(Plate, on_delete=models.CASCADE, related_name='items')
    dish = models.ForeignKey('dining.Dish', on_delete=models.PROTECT, related_name='plate_items')
    servings = models.DecimalField(max_digits=2, decimal_places=1, default=Decimal('1'))

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['plate', 'dish'], name='one_entry_per_plate_dish'),
            models.CheckConstraint(condition=Q(servings__in=SERVINGS), name='plate_servings_half_steps_to_4'),
        ]
        indexes = [models.Index(fields=['dish'], name='plate_item_dish_idx')]


class PlateSave(models.Model):
    """A student saving someone's (or their own) plate: a like, and a "tell me when it's back"."""

    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='saved_plates')
    plate = models.ForeignKey(Plate, on_delete=models.CASCADE, related_name='saves')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['student', 'plate'], name='one_save_per_student_plate')]
