"""Presentation grouping; source dish versions and their feedback stay intact."""
from .models import Dish, MenuItem
from .nutrislice import HALLS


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


def hall_details(hall_id, name):
    return {'hall_id': hall_id, 'name': name, 'label': name.removesuffix(' Dining Hall')}


def halls_for_dishes(dishes):
    """Get hall context separately, so joining menus cannot multiply rating counts."""
    ids = list(dict.fromkeys(dish.pk for dish in dishes))
    found = {pk: {} for pk in ids}
    for start in range(0, len(ids), 500):
        rows = MenuItem.objects.filter(dish_id__in=ids[start:start + 500]).values_list(
            'dish_id', 'menu__dining_hall__hall_id', 'menu__dining_hall__name').distinct()
        for pk, hall_id, name in rows:
            found[pk][hall_id] = hall_details(hall_id, name)
    # Old source versions may no longer have a menu appearance. Their source recipe
    # prefix still identifies the hall; fetch only these JSON objects, in batches.
    missing = [pk for pk in ids if not found[pk]]
    source_halls = {'NDH': '58415', 'SDH': '58414'}
    for start in range(0, len(missing), 500):
        for pk, source in Dish.objects.filter(pk__in=missing[start:start + 500]).values_list('pk', 'source_food_json'):
            prefix = str((source or {}).get('synced_id', '')).partition('.')[0]
            hall_id = source_halls.get(prefix)
            if hall_id:
                found[pk][hall_id] = hall_details(hall_id, HALLS[hall_id])
    return {pk: sorted(halls.values(), key=lambda hall: hall['name']) for pk, halls in found.items()}


def display_name(dish, halls):
    label = ' / '.join(hall['label'] for hall in halls)
    return f'{label} · {dish.name}' if label else dish.name


def distinct_listings(dishes, halls):
    """Collapse metadata-only versions of the same source food within its hall.

    The first source ID remains the detail/review target. No reviews, source records,
    nutrition history, or menu relationships are reassigned or deleted here.
    """
    seen = set()
    result = []
    for dish in dishes:
        key = (dish.food_id, tuple(hall['hall_id'] for hall in halls.get(dish.pk, [])), display_identity(dish))
        if key not in seen:
            seen.add(key)
            result.append(dish)
    return result
