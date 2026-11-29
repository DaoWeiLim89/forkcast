"""Keep DishCorrelation current whenever a review is created, changed, or deleted."""
from django.db.models.signals import post_delete, post_save, pre_delete, pre_save
from django.dispatch import receiver

from feedback.models import Review
from . import services


@receiver(pre_save, sender=Review)
@receiver(pre_delete, sender=Review)
def remember_before(sender, instance, **kwargs):
    if not services._paused:
        instance._family_scores_before = services.family_scores_for(instance.student_id)


@receiver(post_save, sender=Review)
@receiver(post_delete, sender=Review)
def update_correlations(sender, instance, **kwargs):
    before = getattr(instance, '_family_scores_before', None)
    if before is not None:
        services.record_change(instance.student_id, before)
