from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from dining.api import annotated_dishes, dish_summary, parsed_date
from dining.catalog import hall_details
from dining.menu_dates import default_menu_date
from dining.models import Dish, MenuItem
from users.models import Survey
from .engine import Recommender, growth_weight
from .features import blocked_by_survey, dish_features, is_component, is_staple_station
from .services import load_correlations, load_ratings


def implicit_families(user):
    """Dishes the student put on a plate: a weaker "I chose this" signal than a rating."""
    from plates.models import PlateItem
    result = {}
    for family, when in PlateItem.objects.filter(plate__student=user).values_list('dish__name_key', 'plate__created_at'):
        result[family] = max(result.get(family, 0), growth_weight(when))
    return result


def menu_candidates(day, hall=None, meal=None):
    """One candidate per (hall, dish family) on the chosen menus, skipping staple stations."""
    items = MenuItem.objects.filter(menu__date=day).values_list(
        'dish_id', 'dish__name_key', 'dish__name', 'dish__calories', 'station', 'menu__meal', 'menu__dining_hall__hall_id', 'menu__dining_hall__name')
    if hall:
        items = items.filter(menu__dining_hall__hall_id=hall)
    if meal:
        items = items.filter(menu__meal__iexact=meal)
    found = {}
    for dish_id, family, name, calories, station, meal_name, hall_id, hall_name in items.order_by('dish_id'):
        if is_staple_station(station) or is_component(name, calories):
            continue
        entry = found.setdefault((hall_id, family), {'dish_id': dish_id, 'family': family, 'meals': set(),
                                                     'hall': hall_details(hall_id, hall_name)})
        entry['meals'].add(meal_name)
    return list(found.values())


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def index(request):
    params = request.query_params
    day = parsed_date(params['date']) if params.get('date') else default_menu_date()
    try:
        limit = min(50, max(1, int(params.get('limit', 20))))
    except ValueError:
        raise ValidationError({'limit': 'Use a whole number.'})
    candidates = menu_candidates(day, params.get('hall'), params.get('meal')) if day else []
    dishes = {d.pk: d for d in annotated_dishes().filter(pk__in=[c['dish_id'] for c in candidates]).defer('source_food_json')}
    user = request.user
    survey = Survey.objects.filter(student=user).first()
    ratings = load_ratings()
    implicit = implicit_families(user)
    own = ratings.by_user.get(user.pk, {})
    recommender = Recommender(ratings, load_correlations(set(own) | set(implicit)),
                              {s.student_id: s for s in Survey.objects.only('student_id', 'favorite_cuisines')})
    names = dict(Dish.objects.filter(name_key__in=set(own) | set(implicit)).values_list('name_key', 'name'))
    results = []
    for candidate in candidates:
        dish = dishes[candidate['dish_id']]
        features = dish_features(dish)
        if blocked_by_survey(features, survey, dish.ingredients):
            continue
        if candidate['family'] in own and own[candidate['family']][0] <= 2:
            continue  # the student already told us they dislike it
        score, signals, reason = recommender.predict(user.pk, candidate['family'], features, survey, implicit, names)
        results.append((score, {**dish_summary(dish, [candidate['hall']]), 'reason': reason,
                                'predicted_rating': round(score, 2), 'signals': signals,
                                'meals': sorted(candidate['meals'])}))
    results.sort(key=lambda item: (-item[0], item[1]['display_name']))
    # Dishes the student already rated highly are listed separately, so suggestions stay new.
    favorites = [item[1] for item in results if 'own_rating' in item[1]['signals']]
    suggestions = [item[1] for item in results if 'own_rating' not in item[1]['signals']]
    return Response({'date': day, 'rated_count': len(own), 'results': suggestions[:limit], 'favorites': favorites[:limit],
                     'note': 'Suggestions combine your survey, your ratings, and students with similar taste. '
                             'Check each dish’s ingredients and allergens; labels are not a guarantee of allergy safety.'})
