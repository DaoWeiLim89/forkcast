from collections import OrderedDict
from datetime import date
from django.db.models import Avg, Count, Min, Max, Prefetch
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.exceptions import ValidationError
from django.conf import settings

from .models import Dish, DiningHall, Menu, RefreshRun
from .catalog import distinct_listings, display_name, halls_for_dishes, hall_details, text
from .menu_dates import campus_today, default_menu_date, published_menus


def dish_summary(dish, halls=None):
    halls = halls or []
    return {'id': dish.pk, 'food_id': dish.food_id, 'food_version_id': dish.food_version_id, 'name': dish.name, 'labels': dish.diet_and_allergen_labels,
            'display_name': display_name(dish, halls), 'halls': halls,
            'calories': dish.calories, 'g_protein': dish.g_protein, 'g_carbs': dish.g_carbs, 'g_fat': dish.g_fat,
            'average_rating': getattr(dish, 'average_rating', None),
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
    fields = ('status', 'started_at', 'finished_at', 'start_date', 'end_date', 'menus', 'items')
    runs = RefreshRun.objects.exclude(status='dry-run').order_by('-started_at')
    return Response({**dates, 'today': campus_today(), 'default_date': default_menu_date(),
                     'halls': list(DiningHall.objects.values('id', 'hall_id', 'name')),
                     'meals': list(Menu.objects.order_by('meal').values_list('meal', flat=True).distinct()),
                     # Lets anyone check from the website whether the scheduled refresh is running.
                     'last_refresh': runs.values(*fields).first(),
                     'last_successful_refresh': runs.filter(status='ok').values(*fields).first(),
                     'photo_assist': bool(settings.ANTHROPIC_API_KEY)})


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


def dish_schedule(dish):
    """Per hall: recent and upcoming dates for this dish's family, and a forecast if none are published."""
    from plates.forecast import availability
    hall_ids = Menu.objects.filter(items__dish__name_key=dish.name_key).values_list('dining_hall_id', flat=True).distinct()
    result = []
    for hall in DiningHall.objects.filter(pk__in=list(hall_ids)).order_by('name'):
        info = availability(hall.pk, [dish.name_key])
        result.append({'hall': hall.name, 'upcoming': info['upcoming'][:5], 'forecast': info['forecast'],
                       'times_served': info['times_available'], 'last_served': info['last_available'],
                       'published_through': info['published_through']})
    return result


def often_eaten_with(dish, limit=5):
    """Dishes most often on the same plate as this one (a self-join of plate items)."""
    from django.db import connection
    with connection.cursor() as cursor:
        cursor.execute("""
            SELECT MIN(d2.id), MIN(d2.name), COUNT(DISTINCT p2.plate_id) AS plates
            FROM plates_plateitem p1
            JOIN dining_dish d1 ON d1.id = p1.dish_id
            JOIN plates_plateitem p2 ON p2.plate_id = p1.plate_id
            JOIN dining_dish d2 ON d2.id = p2.dish_id
            JOIN plates_plate p ON p.id = p1.plate_id
            WHERE d1.name_key = %s AND d2.name_key <> %s AND p.is_public
            GROUP BY d2.name_key
            ORDER BY plates DESC, MIN(d2.name)
            LIMIT %s""", [dish.name_key, dish.name_key, limit])
        return [{'id': row[0], 'name': row[1], 'plates': row[2]} for row in cursor.fetchall()]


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
    result['schedule'] = dish_schedule(dish)
    result['often_with'] = often_eaten_with(dish)
    if request.user.is_authenticated:
        review = dish.reviews.filter(student=request.user).first()
        result['my_review'] = review_data(review, request.user) if review else None
    return Response(result)
