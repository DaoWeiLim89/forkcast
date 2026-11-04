import re
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from dining.api import annotated_dishes, dish_summary
from dining.models import MenuItem
from dining.menu_dates import default_menu_date
from dining.catalog import halls_for_dishes
from users.models import Survey


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def index(request):
    survey = Survey.objects.filter(student=request.user).first()
    latest = default_menu_date()
    dishes = list(annotated_dishes().filter(pk__in=MenuItem.objects.filter(menu__date=latest).values('dish_id')).defer('source_food_json'))
    halls = halls_for_dishes(dishes)
    own = dict(request.user.review_set.values_list('dish_id', 'score'))
    results = []
    cuisine_words = {'Indian': ['curry', 'masala', 'dal', 'tikka'], 'Italian': ['pasta', 'pizza', 'marinara', 'risotto'],
                     'Mexican': ['taco', 'burrito', 'quesadilla', 'salsa'], 'Chinese': ['stir fry', 'lo mein', 'kung pao'],
                     'Mediterranean': ['hummus', 'falafel', 'tzatziki'], 'American': ['burger', 'meatloaf', 'macaroni']}
    for dish in dishes:
        labels = {label.lower() for label in dish.diet_and_allergen_labels}
        if survey and labels.intersection(allergy.lower() for allergy in survey.allergies):
            continue
        if own.get(dish.pk) is not None and own[dish.pk] <= 2:
            continue
        restrictions = survey.dietary_restrictions if survey else []
        if any(r in restrictions and r not in labels for r in ['vegetarian', 'vegan']):
            continue
        excluded = {'gluten-free': {'wheat', 'gluten'}, 'dairy-free': {'dairy', 'milk'}, 'nut-free': {'peanuts', 'tree nuts', 'nuts'}}
        if any(labels & excluded.get(r, set()) for r in restrictions):
            continue
        text = (dish.name + ' ' + dish.ingredients).lower()
        if survey and any(re.search(r'(?<!\w)' + re.escape(ingredient.lower()) + r'(?!\w)', text)
                          for ingredient in survey.disliked_ingredients):
            continue
        matches = [c for c in (survey.favorite_cuisines if survey else []) if any(word in text for word in cuisine_words.get(c, []))]
        score = (own.get(dish.pk) or 0) + (dish.average_rating or 0) + len(matches) * 2
        reason = 'Matches your interest in ' + ', '.join(matches) if matches else ('You rated this dish highly' if (own.get(dish.pk) or 0) >= 4 else '')
        results.append((score, {**dish_summary(dish, halls[dish.pk]), 'reason': reason}))
    results.sort(key=lambda item: (-item[0], item[1]['name']))
    return Response({'date': latest, 'results': [item[1] for item in results[:20]],
                     'note': 'Suggestions use saved preferences, ratings, and available labels. Check each dish’s ingredients and allergens; labels are not a guarantee of allergy safety.'})
