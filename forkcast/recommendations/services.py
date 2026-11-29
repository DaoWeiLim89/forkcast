"""Database side of the recommender: loading ratings and maintaining DishCorrelation."""
from contextlib import contextmanager

from django.db import transaction
from django.db.models import Q

from feedback.models import Review
from .engine import FIELDS, Ratings, build_sums, correlation, user_change_delta
from .models import DishCorrelation

_paused = False


@contextmanager
def paused_updates():
    """Skip per-review updates during bulk changes; call rebuild_correlations() afterwards."""
    global _paused
    _paused = True
    try:
        yield
    finally:
        _paused = False


def review_rows(queryset=None):
    queryset = Review.objects.all() if queryset is None else queryset
    return queryset.values_list('student_id', 'dish__name_key', 'score', 'updated_at', 'student__is_synthetic')


def load_ratings():
    return Ratings(review_rows())


def family_scores_for(user_id):
    return Ratings(review_rows(Review.objects.filter(student_id=user_id))).by_user.get(user_id, {})


def apply_delta(delta):
    """Add one student's change into the stored sums, in a single transaction."""
    if not delta:
        return
    with transaction.atomic():
        keys = list(delta)
        existing = {}
        for start in range(0, len(keys), 200):
            condition = Q()
            for a, b in keys[start:start + 200]:
                condition |= Q(key_a=a, key_b=b)
            for row in DishCorrelation.objects.select_for_update().filter(condition):
                existing[(row.key_a, row.key_b)] = row
        create, update, remove = [], [], []
        for key, change in delta.items():
            row = existing.get(key)
            values = [getattr(row, f) + d for f, d in zip(FIELDS, change)] if row else change
            if round(values[0]) <= 0:
                if row:
                    remove.append(row.pk)
                continue
            values[0] = round(values[0])
            if row:
                for field, value in zip(FIELDS, values):
                    setattr(row, field, value)
                update.append(row)
            else:
                create.append(DishCorrelation(key_a=key[0], key_b=key[1], **dict(zip(FIELDS, values))))
        DishCorrelation.objects.filter(pk__in=remove).delete()
        DishCorrelation.objects.bulk_update(update, list(FIELDS) + ['updated_at'], batch_size=500)
        DishCorrelation.objects.bulk_create(create, batch_size=500)


def record_change(user_id, before):
    if not _paused:
        apply_delta(user_change_delta(before, family_scores_for(user_id)))


@transaction.atomic
def rebuild_correlations():
    sums = build_sums(load_ratings())
    DishCorrelation.objects.all().delete()
    DishCorrelation.objects.bulk_create(
        [DishCorrelation(key_a=a, key_b=b, **dict(zip(FIELDS, row))) for (a, b), row in sums.items()],
        batch_size=1000)
    return len(sums)


def load_correlations(families):
    """Correlations for pairs touching `families` only (indexed on both keys)."""
    families = list(families)
    result = {}
    for start in range(0, len(families), 400):
        chunk = families[start:start + 400]
        rows = DishCorrelation.objects.filter(Q(key_a__in=chunk) | Q(key_b__in=chunk)).values_list('key_a', 'key_b', *FIELDS)
        for a, b, *sums in rows:
            rho = correlation(*sums)
            if rho:
                result[(a, b)] = rho
    return result
