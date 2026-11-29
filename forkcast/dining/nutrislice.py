"""Read published Nutrislice weeks and normalize them for the live menu refresh."""
import hashlib
import json
import math
import time
from datetime import date, timedelta
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .models import dish_name_key


BASE = 'https://nd.api.nutrislice.com'
HALLS = {'58415': 'North Dining Hall', '58414': 'South Dining Hall'}
MEALS = {'28582': 'Breakfast', '28583': 'Lunch', '28863': 'Dinner', '28865': 'Brunch'}
NUTRIENTS = (
    'calories', 'g_fat', 'g_saturated_fat', 'g_trans_fat', 'mg_cholesterol',
    'g_carbs', 'g_added_sugar', 'g_sugar', 'mg_potassium', 'mg_sodium', 'g_fiber',
    'g_protein', 'mg_iron', 'mg_calcium', 'mg_vitamin_c', 'iu_vitamin_a',
    're_vitamin_a', 'mcg_vitamin_a', 'mg_vitamin_d', 'mcg_vitamin_d',
)


def number(value):
    if value is None or value == '':
        return None
    result = float(value)
    if not math.isfinite(result):
        raise ValueError('Non-finite source nutrient/serving size')
    return result


def food_values(food):
    if not isinstance(food, dict) or not food.get('id') or not food.get('name'):
        raise ValueError('Source food is missing its ID or name')
    serving = food.get('serving_size_info') or {}
    nutrition = food.get('rounded_nutrition_info') or {}
    # Same hash convention as the historical collector: old dish/version IDs stay valid.
    version = hashlib.sha256(json.dumps(food, sort_keys=True).encode()).hexdigest()
    return {
        'food_version_id': version, 'food_id': str(food['id']), 'name': food['name'],
        'name_key': dish_name_key(food['name']),
        'description': food.get('description') or '', 'ingredients': food.get('ingredients') or '',
        'serving_size_amount': number(serving.get('serving_size_amount')),
        'serving_size_unit': serving.get('serving_size_unit') or '',
        **{field: number(nutrition.get(field)) for field in NUTRIENTS},
        'diet_and_allergen_labels': [icon['name'] for icon in (food.get('icons') or {}).get('food_icons', [])
                                    if icon.get('enabled') and icon.get('name')],
        'has_nutrition_info': food.get('has_nutrition_info'), 'source_food_json': food,
    }


def fetch_week(url):
    """Bounded retries; a source outage never becomes an empty successful menu."""
    for attempt in range(3):
        try:
            request = Request(url, headers={'User-Agent': 'Forkcast-ND-course-project/1.0', 'Accept': 'application/json'})
            with urlopen(request, timeout=30) as response:
                return json.load(response)
        except HTTPError as error:
            if error.code not in (429, 500, 502, 503, 504) or attempt == 2:
                raise
            retry_after = error.headers.get('Retry-After', '')
            delay = float(retry_after) if retry_after.isdigit() else 2 ** (attempt + 1)
            if delay > 60:
                raise
            time.sleep(delay)
        except (URLError, TimeoutError):
            if attempt == 2:
                raise
            time.sleep(2 ** (attempt + 1))


def collect_menus(start, end, *, today, request_delay=1, fetch=None, progress=None):
    """Fetch the entire bounded window before any database writes occur.

    Missing days/unpublished menus are not evidence that an existing meal vanished.
    Explicit published empty days are snapshots too, so genuine removals can be applied.
    """
    fetch = fetch or fetch_week
    foods, snapshots, seen_days = {}, [], set()
    week = start - timedelta(days=(start.weekday() + 1) % 7)
    while week <= end:
        for hall_id, hall in HALLS.items():
            for meal_id, meal in MEALS.items():
                url = f'{BASE}/menu/api/weeks/school/{hall_id}/menu-type/{meal_id}/{week.year}/{week.month}/{week.day}'
                if request_delay:
                    time.sleep(request_delay)
                try:
                    data = fetch(url)
                except HTTPError as error:
                    if error.code == 404 and week > today:
                        continue  # No published page for this future week yet.
                    raise
                if not isinstance(data, dict) or not isinstance(data.get('days'), list):
                    raise ValueError(f'Invalid weekly response: {url}')
                if progress:
                    progress(f'{week}: {hall}, {meal}')
                for day in data['days']:
                    day_date = date.fromisoformat(day['date'])
                    if not week <= day_date < week + timedelta(days=7):
                        raise ValueError(f'Day outside its requested source week: {url}')
                    if not start <= day_date <= end:
                        continue
                    key = (hall_id, meal_id, day_date)
                    if key in seen_days:
                        raise ValueError(f'Duplicate source day: {key}')
                    seen_days.add(key)
                    items = day.get('menu_items')
                    if not isinstance(items, list):
                        raise ValueError(f'Missing menu_items: {key}')
                    if day.get('has_unpublished_menus') and not any(item.get('food') for item in items):
                        continue
                    stations = {str(item.get('station_id') or ''): item.get('text') or ''
                                for item in items if item.get('is_station_header')}
                    entries = {}
                    for item in items:
                        if not item.get('food'):
                            continue
                        values = food_values(item['food'])
                        version = values['food_version_id']
                        foods[version] = values
                        station_id = str(item.get('station_id') or '')
                        # Matches the existing MenuItem uniqueness constraint.
                        entries.setdefault((version, station_id), {
                            'food_version_id': version, 'station_id': station_id,
                            'station': stations.get(station_id, ''), 'name': values['name'],
                            'menu_item_id': str(item['id']), 'source_url': url,
                            'source_last_updated': str(data.get('last_updated') or ''),
                            'source_item_json': {k: v for k, v in item.items() if k != 'food'},
                        })
                    snapshots.append({'hall_id': hall_id, 'hall': hall, 'meal_id': meal_id,
                                      'meal': meal, 'date': day_date, 'items': list(entries.values())})
        week += timedelta(days=7)
    return foods, snapshots
