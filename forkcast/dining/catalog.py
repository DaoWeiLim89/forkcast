"""Presentation grouping; source dish versions and their feedback stay intact."""
from .models import Dish


NUTRIENTS = tuple(field.name for field in Dish._meta.fields
                  if field.name.startswith(('g_', 'mg_', 'mcg_', 'iu_', 're_')))
DISPLAY_FIELDS = ('name', 'description', 'ingredients', 'serving_size_amount',
                  'serving_size_unit', 'calories', 'has_nutrition_info') + NUTRIENTS


def text(value):
    return ' '.join((value or '').split()).casefold()


def display_identity(dish):
    values = tuple(text(value) if isinstance(value, str) else value
                   for value in (getattr(dish, field) for field in DISPLAY_FIELDS))
    labels = tuple(sorted(text(label) for label in dish.diet_and_allergen_labels))
    if not dish.ingredients and dish.calories is None and dish.serving_size_amount is None and not labels:
        return ('source', dish.food_id, values, labels)
    return ('facts', values, labels)


def distinct_listings(dishes):
    """Collapse identical displayed food facts, never just matching names.

    The first source ID remains the detail/review target. No reviews, source records,
    nutrition history, or menu relationships are reassigned or deleted here.
    """
    seen = set()
    result = []
    for dish in dishes:
        key = display_identity(dish)
        if key not in seen:
            seen.add(key)
            result.append(dish)
    return result
