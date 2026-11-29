import json
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Count, F, FloatField, OuterRef, Q, Subquery, Sum, Value
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view, parser_classes, permission_classes, throttle_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle

from dining.catalog import display_name, hall_details
from dining.menu_dates import campus_today
from dining.models import Dish, Menu, MenuItem
from .forecast import availability
from .models import HALF_STEPS, SERVINGS, Plate, PlateItem, PlateSave
from .photos import process_photo

NUTRIENTS = ('calories', 'g_protein', 'g_carbs', 'g_fat', 'g_fiber', 'g_sugar', 'mg_sodium')
MAX_ITEMS = 12
PAGE = 30


def with_totals(queryset):
    """Plate nutrition = Σ servings × nutrient, computed in SQL. Save counts use a subquery so
    the item join cannot multiply them."""
    saves = PlateSave.objects.filter(plate=OuterRef('pk')).values('plate').annotate(c=Count('pk')).values('c')
    return queryset.annotate(
        **{f'total_{n}': Sum(F('items__servings') * F(f'items__dish__{n}'), output_field=FloatField()) for n in NUTRIENTS},
        missing_nutrition=Count('items', filter=Q(items__dish__calories__isnull=True)),
        save_count=Coalesce(Subquery(saves), Value(0)),
    )


def media_url(field):
    return field.url if field else None


def plate_data(plate, user, saved_ids=frozenset()):
    hall = plate.menu.dining_hall
    halls = [hall_details(hall.hall_id, hall.name)]
    items = [{'dish': item.dish_id, 'name': item.dish.name, 'display_name': display_name(item.dish, halls),
              'servings': item.servings, 'calories': item.dish.calories, 'g_protein': item.dish.g_protein}
             for item in plate.items.all()]
    return {
        'id': plate.pk, 'author': plate.student.username, 'is_owner': user.is_authenticated and plate.student_id == user.pk,
        'menu': {'id': plate.menu_id, 'date': plate.menu.date, 'meal': plate.menu.meal, 'hall': hall.name,
                 'hall_id': hall.hall_id},
        'caption': plate.caption, 'rating': plate.rating, 'is_public': plate.is_public,
        'photo_url': media_url(plate.photo), 'thumbnail_url': media_url(plate.thumbnail),
        'created_at': plate.created_at, 'items': items,
        'nutrition': {n: round(getattr(plate, f'total_{n}') or 0, 1) for n in NUTRIENTS},
        'missing_nutrition': plate.missing_nutrition, 'save_count': plate.save_count,
        'my_saved': plate.pk in saved_ids,
    }


def plates_queryset():
    return with_totals(Plate.objects.select_related('student', 'menu__dining_hall').prefetch_related('items__dish'))


def saved_ids_for(user, plates):
    if not user.is_authenticated:
        return frozenset()
    return frozenset(PlateSave.objects.filter(student=user, plate__in=[p.pk for p in plates]).values_list('plate_id', flat=True))


def serialize(plates, user):
    plates = list(plates)
    saved = saved_ids_for(user, plates)
    return [plate_data(p, user, saved) for p in plates]


def parse_items(raw, menu):
    if isinstance(raw, str):
        try:
            raw = json.loads(raw or '[]')
        except json.JSONDecodeError:
            raise ValidationError({'items': 'Send items as a JSON list.'})
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_ITEMS:
        raise ValidationError({'items': f'Choose between 1 and {MAX_ITEMS} dishes.'})
    items = {}
    for entry in raw:
        try:
            dish_id = int(entry['dish'])
            servings = Decimal(str(entry.get('servings', 1)))
        except (KeyError, TypeError, ValueError, InvalidOperation):
            raise ValidationError({'items': 'Each item needs a dish id and servings.'})
        if servings not in SERVINGS:
            raise ValidationError({'items': 'Servings go from 0.5 to 4 in half steps.'})
        items[dish_id] = servings
    on_menu = set(MenuItem.objects.filter(menu=menu, dish_id__in=items).values_list('dish_id', flat=True))
    if on_menu != set(items):
        raise ValidationError({'items': 'Every dish must be on the menu for that meal.'})
    return items


def parse_rating(value):
    if value in (None, '', 'null'):
        return None
    try:
        rating = Decimal(str(value))
    except InvalidOperation:
        raise ValidationError({'rating': 'Use a rating from 0.5 to 5.'})
    if rating not in HALF_STEPS:
        raise ValidationError({'rating': 'Use half-star steps from 0.5 to 5.'})
    return rating


def flag(value, default=True):
    if value is None:
        return default
    return str(value).lower() in {'1', 'true', 'yes', 'on'}


def apply_fields(plate, data, files, creating):
    if 'caption' in data:
        caption = str(data.get('caption') or '')
        if len(caption) > 500:
            raise ValidationError({'caption': 'Keep captions under 500 characters.'})
        plate.caption = caption
    if 'rating' in data or creating:
        plate.rating = parse_rating(data.get('rating'))
    if 'is_public' in data or creating:
        plate.is_public = flag(data.get('is_public'))
    if files.get('photo'):
        full, thumb, _ = process_photo(files['photo'])
        if plate.photo:
            plate.photo.delete(save=False)
            plate.thumbnail.delete(save=False)
        plate.photo.save(full.name, full, save=False)
        plate.thumbnail.save(thumb.name, thumb, save=False)
    elif flag(data.get('remove_photo'), default=False) and plate.photo:
        plate.photo.delete(save=False)
        plate.thumbnail.delete(save=False)


@api_view(['GET', 'POST'])
@permission_classes([AllowAny])
@parser_classes([JSONParser, MultiPartParser, FormParser])
def plates(request):
    user = request.user
    if request.method == 'GET':
        params = request.query_params
        qs = plates_queryset()
        if params.get('mine'):
            if not user.is_authenticated:
                raise PermissionDenied('Sign in to see your plates.')
            qs = qs.filter(student=user)
        else:
            qs = qs.filter(Q(is_public=True) | Q(student_id=user.pk if user.is_authenticated else None))
        if params.get('saved'):
            if not user.is_authenticated:
                raise PermissionDenied('Sign in to see saved plates.')
            # Subqueries, not joins: a join here would multiply the nutrition sums.
            qs = qs.filter(pk__in=PlateSave.objects.filter(student=user).values('plate_id'))
        if params.get('menu'):
            qs = qs.filter(menu_id=_int(params['menu'], 'menu'))
        if params.get('dish'):
            family = get_object_or_404(Dish, pk=_int(params['dish'], 'dish')).name_key
            qs = qs.filter(pk__in=PlateItem.objects.filter(dish__name_key=family).values('plate_id'))
        order = ['-save_count', '-created_at'] if params.get('sort') == 'popular' else ['-created_at']
        offset = max(0, _int(params.get('offset', 0), 'offset'))
        count = qs.count()
        return Response({'count': count, 'results': serialize(qs.order_by(*order, '-pk')[offset:offset + PAGE], user)})
    if not user.is_authenticated:
        raise PermissionDenied('Sign in to post a plate.')
    menu = get_object_or_404(Menu, pk=_int(request.data.get('menu'), 'menu'))
    items = parse_items(request.data.get('items'), menu)
    with transaction.atomic():
        plate = Plate(student=user, menu=menu)
        apply_fields(plate, request.data, request.FILES, creating=True)
        plate.save()
        PlateItem.objects.bulk_create([PlateItem(plate=plate, dish_id=d, servings=s) for d, s in items.items()])
    return Response(serialize([plates_queryset().get(pk=plate.pk)], user)[0], status=201)


def _int(value, name):
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValidationError({name: 'Use a whole number.'})


def visible_plate(request, pk):
    plate = get_object_or_404(plates_queryset(), pk=pk)
    if not plate.is_public and plate.student_id != request.user.pk:
        raise PermissionDenied('This plate is private.')
    return plate


@api_view(['GET', 'PUT', 'PATCH', 'DELETE'])
@permission_classes([AllowAny])
@parser_classes([JSONParser, MultiPartParser, FormParser])
def plate_detail(request, pk):
    plate = visible_plate(request, pk)
    if request.method == 'GET':
        return Response(serialize([plate], request.user)[0])
    if plate.student_id != request.user.pk:
        raise PermissionDenied('Only the author can change this plate.')
    if request.method == 'DELETE':
        if plate.photo:
            plate.photo.delete(save=False)
            plate.thumbnail.delete(save=False)
        plate.delete()
        return Response(status=204)
    with transaction.atomic():
        if 'items' in request.data:
            items = parse_items(request.data.get('items'), plate.menu)
            plate.items.all().delete()
            PlateItem.objects.bulk_create([PlateItem(plate=plate, dish_id=d, servings=s) for d, s in items.items()])
        apply_fields(plate, request.data, request.FILES, creating=False)
        plate.save()
    return Response(serialize([plates_queryset().get(pk=plate.pk)], request.user)[0])


@api_view(['PUT', 'DELETE'])
@permission_classes([IsAuthenticated])
def save_plate(request, pk):
    plate = visible_plate(request, pk)
    if request.method == 'PUT':
        PlateSave.objects.get_or_create(student=request.user, plate=plate)
    else:
        PlateSave.objects.filter(student=request.user, plate=plate).delete()
    return Response(serialize([plates_queryset().get(pk=plate.pk)], request.user)[0])


def plate_families(plate):
    names = {}
    for item in plate.items.all():
        names.setdefault(item.dish.name_key, item.dish.name)
    return names


@api_view(['GET'])
@permission_classes([AllowAny])
def plate_availability(request, pk):
    plate = visible_plate(request, pk)
    names = plate_families(plate)
    hall = plate.menu.dining_hall
    return Response({'plate': plate.pk, 'hall': hall.name, **availability(hall.pk, names, names)})


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def watchlist(request):
    """The student's saved and own plates, with when each can next be eaten."""
    saved = PlateSave.objects.filter(student=request.user).values('plate_id')
    plates = list(plates_queryset().filter(Q(pk__in=saved) | Q(student=request.user)).order_by('-created_at')[:12])
    results = []
    today = campus_today()
    for plate, data in zip(plates, serialize(plates, request.user)):
        names = plate_families(plate)
        info = availability(plate.menu.dining_hall_id, names, names, today)
        upcoming = info['upcoming'][0] if info['upcoming'] else None
        expected = info['forecast']['expected_date'] if info['forecast'] and info['forecast'].get('expected_date') else None
        results.append({**data, 'next': upcoming, 'forecast': info['forecast'],
                        'sort': (upcoming or {}).get('date') or expected})
    results.sort(key=lambda r: (r['sort'] is None, r['sort'] or today))
    for row in results:
        row.pop('sort')
    return Response({'results': results})


class PhotoAssistThrottle(UserRateThrottle):
    """Each photo analysis is a paid API call, so cap it per student (settings: photo_assist)."""
    scope = 'photo_assist'


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@throttle_classes([PhotoAssistThrottle])
@parser_classes([MultiPartParser, FormParser])
def analyze_photo(request):
    """Suggest which of a menu's dishes are in a plate photo. The student confirms before saving."""
    from . import ai
    if not ai.enabled():
        return Response({'detail': 'Photo assist is not configured on this server.'}, status=503)
    menu = get_object_or_404(Menu, pk=_int(request.data.get('menu'), 'menu'))
    if not request.FILES.get('photo'):
        raise ValidationError({'photo': 'Attach a photo of your plate.'})
    _, _, jpeg = process_photo(request.FILES['photo'])
    items = MenuItem.objects.filter(menu=menu).select_related('dish').order_by('station', 'dish__name')
    dishes = {}
    for item in items:
        if item.dish_id not in dishes:
            item.dish.station = item.station
            dishes[item.dish_id] = item.dish
    try:
        return Response(ai.analyze(jpeg, list(dishes.values())))
    except ai.PhotoAssistError as error:
        return Response({'detail': str(error)}, status=503)
