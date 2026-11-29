from django.db import models
from django.db.models import F, Q


class DishCorrelation(models.Model):
    """Running sums for one unordered pair of dish families (Dish.name_key).

    The correlation itself is computed from these sums when read
    (recommendations.engine.correlation), so a new, changed, or deleted review only
    adds or subtracts that student's contribution to the affected pairs.
    Weights grow with review date (see engine.growth_weight), which makes older and
    synthetic reviews count less without ever rewriting old rows.
    """

    key_a = models.CharField(max_length=255)
    key_b = models.CharField(max_length=255, db_index=True)
    n = models.IntegerField()            # students who rated both dishes
    w = models.FloatField()              # sum of weights
    w2 = models.FloatField()             # sum of squared weights (for the effective count)
    sx = models.FloatField()             # weighted sum of ratings of dish a
    sy = models.FloatField()             # ... of dish b
    sxx = models.FloatField()
    syy = models.FloatField()
    sxy = models.FloatField()
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['key_a', 'key_b'], name='one_row_per_dish_pair'),
            models.CheckConstraint(condition=Q(key_a__lt=F('key_b')), name='dish_pair_stored_once'),
            models.CheckConstraint(condition=Q(n__gte=1), name='dish_pair_has_raters'),
        ]

    def __str__(self):
        return f'{self.key_a} ~ {self.key_b} (n={self.n})'
