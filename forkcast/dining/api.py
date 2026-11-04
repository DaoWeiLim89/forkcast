from collections import OrderedDict
from datetime import date
from django.db.models import Avg, Count, Min, Max, Prefetch
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.exceptions import ValidationError
from .models import Dish, DiningHall, Menu
from .catalog import distinct_listings, display_name, halls_for_dishes, hall_details, text
from .menu_dates import campus_today, default_menu_date, published_menus


def dish_summary(dish, halls=None):
    halls = halls or []
    return {'id': dish.pk, 'food_id': dish.food_id, 'food_version_id': dish.food_version_id, 'name': dish.name, 'labels': dish.diet_and_allergen_labels,
            'display_name': display_name(dish, halls), 'halls': halls,
            'calories': dish.calories, 'average_rating': getattr(dish, 'average_rating', None),
            'serving_size_amount': dish.serving_size_amount, 'serving_size_unit': dish.serving_size_unit,
            'rating_count': getattr(dish, 'rating_count', 0)}


def annotated_dishes():
    return Dish.objects.annotate(average_rating=Avg('reviews__score'), rating_count=Count('reviews__score'))


def parsed_date(value):
    try:
        return date.fromisoformat(value)
    except (ValueError, TypeError):
        raise ValidationError({'date': 'Use a date in YYYY-MM-DD format.'})


@api_view(['GET'])
@permission_classes([AllowAny])
def metadata(request):
    dates = published_menus().aggregate(first_date=Min('date'), last_date=Max('date'))
    return Response({**dates, 'today': campus_today(), 'default_date': default_menu_date(),
                     'halls': list(DiningHall.objects.values('id', 'hall_id', 'name')),
                     'meals': list(Menu.objects.order_by('meal').values_list('meal', flat=True).distinct())})


@api_view(['GET'])
@permission_classes([AllowAny])
def menus(request):
    qs = Menu.objects.select_related('dining_hall')
    if request.query_params.get('date'):
        qs = qs.filter(date=parsed_date(request.query_params['date']))
    else:
        qs = qs.filter(date=default_menu_date())
    if request.query_params.get('hall'):
        qs = qs.filter(dining_hall__hall_id=request.query_params['hall'])
    if request.query_params.get('meal'):
        qs = qs.filter(meal__iexact=request.query_params['meal'])
    result = []
    for menu in qs.prefetch_related(Prefetch('items__dish', queryset=annotated_dishes())).order_by('dining_hall__name', 'meal'):
        stations = OrderedDict()
        for item in menu.items.all():
            halls = [hall_details(menu.dining_hall.hall_id, menu.dining_hall.name)]
            stations.setdefault((item.station_id, item.station or 'Other'), []).append({**dish_summary(item.dish, halls), 'menu_item_id': item.menu_item_id})
        result.append({'id': menu.pk, 'hall': menu.dining_hall.name, 'date': menu.date,
                       'meal': menu.meal, 'stations': [{'station_id': station_id, 'name': name, 'dishes': dishes} for (station_id, name), dishes in stations.items()]})
    return Response({'menus': result})


@api_view(['GET'])
@permission_classes([AllowAny])
def dishes(request):
    qs = annotated_dishes().order_by('name', 'pk')
    query = text(request.query_params.get('q', '').replace('·', ' '))
    try:
        offset = max(0, int(request.query_params.get('offset', 0)))
    except ValueError:
        raise ValidationError({'offset': 'Use a whole number.'})
    candidates = list(qs.defer('source_food_json'))
    halls = halls_for_dishes(candidates)
    if query:
        candidates = [dish for dish in candidates if all(word in text(
            display_name(dish, halls[dish.pk]) + ' ' + ' '.join(hall['name'] for hall in halls[dish.pk]))
            for word in query.split())]
    # Keep hall-specific source foods separate; only collapse their equivalent
    # metadata revisions, before counting/pagination.
    listings = distinct_listings(candidates, halls)
    return Response({'count': len(listings), 'results': [dish_summary(d, halls[d.pk]) for d in listings[offset:offset+30]]})


@api_view(['GET'])
@permission_classes([AllowAny])
def dish_detail(request, pk):
    dish = get_object_or_404(annotated_dishes(), pk=pk)
    result = {**dish_summary(dish, halls_for_dishes([dish])[dish.pk]), 'description': dish.description, 'ingredients': dish.ingredients,
              'serving_size_amount': dish.serving_size_amount, 'serving_size_unit': dish.serving_size_unit,
              'nutrition': {field.name: getattr(dish, field.name) for field in Dish._meta.fields
                            if field.name.startswith(('g_', 'mg_', 'mcg_', 'iu_', 're_'))},
              'my_review': None}
    from feedback.api import review_data, trend_data
    result['trend'] = trend_data(dish, request.user)
    if request.user.is_authenticated:
        review = dish.reviews.filter(student=request.user).first()
        result['my_review'] = review_data(review, request.user) if review else None
    return Response(result)
