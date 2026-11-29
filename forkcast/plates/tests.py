import json
import shutil
import tempfile
from datetime import date, timedelta
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from PIL import Image
from rest_framework.test import APIClient

from dining.models import DiningHall, Dish, Menu, MenuItem
from plates import ai
from plates.forecast import availability, best_period, forecast_next, matching_menus
from plates.models import Plate, PlateItem, PlateSave
from users.models import User

TODAY = date(2026, 11, 2)


def photo_file(name='plate.jpg', size=(64, 48)):
    buffer = BytesIO()
    Image.new('RGB', size, (200, 120, 40)).save(buffer, format='JPEG')
    return SimpleUploadedFile(name, buffer.getvalue(), content_type='image/jpeg')


class ForecastMathTests(TestCase):
    def test_finds_two_week_cycle(self):
        days = [date(2026, 9, 1) + timedelta(days=14 * i) for i in range(5)]
        self.assertEqual(best_period(days), (14, 1.0))
        result = forecast_next(days, days[-1])
        self.assertEqual(result['expected_date'], days[-1] + timedelta(days=14))
        self.assertEqual(result['label'], 'high')

    def test_multi_day_runs_project_from_the_first_day_of_the_run(self):
        start = date(2026, 9, 1)
        days = sorted({start + timedelta(days=14 * i + k) for i in range(4) for k in (0, 1)})
        result = forecast_next(days, days[-1])
        self.assertEqual(result['cycle_days'], 14)
        self.assertEqual(result['expected_date'], days[-2] + timedelta(days=14))

    def test_missed_cycles_lower_confidence(self):
        days = [date(2026, 9, 1) + timedelta(days=7 * i) for i in range(6)]
        on_time = forecast_next(days, days[-1])
        late = forecast_next(days, days[-1] + timedelta(days=15))
        self.assertGreater(on_time['confidence'], late['confidence'])
        self.assertEqual(late['missed_cycles'], 2)
        self.assertGreater(late['expected_date'], days[-1] + timedelta(days=15))

    def test_not_enough_history(self):
        self.assertEqual(forecast_next([date(2026, 9, 1), date(2026, 9, 8)], date(2026, 9, 8))['status'],
                         'not_enough_history')


class PlateFixture(TestCase):
    def setUp(self):
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        override = override_settings(MEDIA_ROOT=self.media)
        override.enable()
        self.addCleanup(override.disable)
        self.north = DiningHall.objects.create(hall_id='58415', name='North Dining Hall')
        self.south = DiningHall.objects.create(hall_id='58414', name='South Dining Hall')
        self.chicken = Dish.objects.create(food_version_id='c1', food_id='1', name='Orange Chicken',
                                           calories=300, g_protein=20, g_carbs=30, g_fat=10)
        self.chicken_v2 = Dish.objects.create(food_version_id='c2', food_id='9', name='Orange Chicken', calories=310)
        self.rice = Dish.objects.create(food_version_id='r', food_id='2', name='Fried Rice', calories=200, g_protein=5)
        self.roll = Dish.objects.create(food_version_id='e', food_id='3', name='Egg Roll')  # no nutrition data
        self.menus = {}
        # Chicken + rice together every 14 days at North dinner; rice alone on the 7-day offsets.
        for offset in range(0, 70, 7):
            day = TODAY - timedelta(days=63) + timedelta(days=offset)
            menu = Menu.objects.create(date=day, dining_hall=self.north, meal_id='28863', meal='Dinner')
            self.menus[day] = menu
            dishes = [self.rice] + ([self.chicken if offset < 35 else self.chicken_v2] if offset % 14 == 0 else [])
            for i, dish in enumerate(dishes + [self.roll]):
                MenuItem.objects.create(menu=menu, dish=dish, menu_item_id=f'{day}-{i}', station='Asian', station_id='a')
        self.first_menu = self.menus[TODAY - timedelta(days=63)]
        self.user = User.objects.create_user(email='a@nd.edu', username='alex', password='x')
        self.other = User.objects.create_user(email='b@nd.edu', username='blair', password='x')
        self.client = APIClient(HTTP_HOST='localhost')
        self.client.force_authenticate(self.user)

    def post_plate(self, items, menu=None, **extra):
        body = {'menu': (menu or self.first_menu).pk, 'items': json.dumps(items), **extra}
        return self.client.post('/api/plates/', body, format='multipart')


class DivisionQueryTests(PlateFixture):
    def test_only_menus_with_every_family_match(self):
        families = ['orange chicken', 'fried rice']
        full = matching_menus(self.north.pk, families, need=2)
        self.assertEqual(len(full), 5)  # days 0, 14, 28, 42, 56; new chicken version still matches
        partial = matching_menus(self.north.pk, families, need=1)
        self.assertEqual(len(partial), 10)
        self.assertEqual(matching_menus(self.south.pk, families, need=1), [])

    def test_availability_forecasts_next_cycle(self):
        with mock.patch('plates.forecast.campus_today', return_value=TODAY):
            info = availability(self.north.pk, ['orange chicken', 'fried rice'], today=TODAY)
        self.assertEqual(info['upcoming'], [])
        self.assertEqual(info['forecast']['cycle_days'], 14)
        self.assertEqual(info['forecast']['expected_date'], TODAY - timedelta(days=7) + timedelta(days=14))


class PlateApiTests(PlateFixture):
    def test_create_plate_with_nutrition_totals_and_photo(self):
        response = self.post_plate([{'dish': self.chicken.pk, 'servings': 1.5}, {'dish': self.rice.pk, 'servings': 1},
                                    {'dish': self.roll.pk, 'servings': 1}],
                                   caption='Friday dinner', rating='4.5', photo=photo_file())
        self.assertEqual(response.status_code, 201, response.data)
        data = response.data
        self.assertEqual(data['nutrition']['calories'], 650.0)  # 1.5 × 300 + 200
        self.assertEqual(data['nutrition']['g_protein'], 35.0)
        self.assertEqual(data['missing_nutrition'], 1)
        self.assertTrue(data['photo_url'].startswith('/api/media/plates/'))
        self.assertTrue(data['thumbnail_url'])

    def test_dish_must_be_on_that_menu(self):
        later = self.menus[TODAY - timedelta(days=56)]  # a rice-only day
        response = self.post_plate([{'dish': self.chicken.pk}], menu=later)
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Plate.objects.exists())

    def test_rejects_bad_servings_rating_and_non_images(self):
        self.assertEqual(self.post_plate([{'dish': self.rice.pk, 'servings': 7}]).status_code, 400)
        self.assertEqual(self.post_plate([{'dish': self.rice.pk}], rating='4.2').status_code, 400)
        fake = SimpleUploadedFile('x.jpg', b'not an image', content_type='image/jpeg')
        self.assertEqual(self.post_plate([{'dish': self.rice.pk}], photo=fake).status_code, 400)

    def test_saves_do_not_multiply_nutrition_totals(self):
        plate_id = self.post_plate([{'dish': self.chicken.pk}, {'dish': self.rice.pk}]).data['id']
        for user in (self.user, self.other):
            client = APIClient(HTTP_HOST='localhost')
            client.force_authenticate(user)
            self.assertEqual(client.put(f'/api/plates/{plate_id}/save/').status_code, 200)
        data = self.client.get('/api/plates/', {'saved': 1}).data['results'][0]
        self.assertEqual(data['save_count'], 2)
        self.assertEqual(data['nutrition']['calories'], 500.0)
        self.assertTrue(data['my_saved'])

    def test_private_plates_and_ownership(self):
        plate_id = self.post_plate([{'dish': self.rice.pk}], is_public='false').data['id']
        other = APIClient(HTTP_HOST='localhost')
        other.force_authenticate(self.other)
        self.assertEqual(other.get(f'/api/plates/{plate_id}/').status_code, 403)
        self.assertEqual(other.get('/api/plates/').data['count'], 0)
        self.assertEqual(self.client.patch(f'/api/plates/{plate_id}/', {'caption': 'mine'}, format='json').status_code, 200)
        self.client.patch(f'/api/plates/{plate_id}/', {'is_public': True}, format='json')
        self.assertEqual(other.delete(f'/api/plates/{plate_id}/').status_code, 403)

    def test_availability_endpoint_and_watchlist(self):
        plate_id = self.post_plate([{'dish': self.chicken.pk}, {'dish': self.rice.pk}]).data['id']
        with mock.patch('plates.forecast.campus_today', return_value=TODAY), \
                mock.patch('plates.api.campus_today', return_value=TODAY):
            data = self.client.get(f'/api/plates/{plate_id}/availability/').data
            self.assertEqual(data['total'], 2)
            self.assertEqual(data['times_available'], 5)
            self.assertEqual(data['forecast']['cycle_days'], 14)
            watch = self.client.get('/api/plates/watchlist/').data['results']
        self.assertEqual(watch[0]['id'], plate_id)

    def test_dish_detail_shows_schedule_and_often_eaten_with(self):
        self.post_plate([{'dish': self.chicken.pk}, {'dish': self.rice.pk}])
        data = self.client.get(f'/api/dishes/{self.rice.pk}/').data
        self.assertEqual(data['often_with'][0]['name'], 'Orange Chicken')
        self.assertEqual(data['schedule'][0]['hall'], 'North Dining Hall')
        self.assertEqual(data['schedule'][0]['times_served'], 10)

    def test_plates_by_dish_family(self):
        self.post_plate([{'dish': self.chicken.pk}])
        self.assertEqual(self.client.get('/api/plates/', {'dish': self.chicken_v2.pk}).data['count'], 1)


class PhotoAssistTests(PlateFixture):
    def fake_client(self, payload, stop_reason='end_turn'):
        message = SimpleNamespace(stop_reason=stop_reason,
                                  content=[SimpleNamespace(type='text', text=json.dumps(payload))])
        client = mock.Mock()
        client.beta.messages.create.return_value = message
        return client

    def test_only_ids_on_the_menu_are_kept_and_servings_snap_to_half_steps(self):
        client = self.fake_client({'items': [{'dish_id': self.chicken.pk, 'servings': 1.3, 'confidence': 'high'},
                                             {'dish_id': 999999, 'servings': 1, 'confidence': 'high'}],
                                   'note': 'Looks like orange chicken.'})
        result = ai.analyze(b'jpeg', [self.chicken, self.rice], client=client)
        self.assertEqual(result['items'], [{'dish': self.chicken.pk, 'servings': Decimal('1.5'), 'confidence': 'high'}])
        kwargs = client.beta.messages.create.call_args.kwargs
        self.assertEqual(kwargs['output_config']['format']['type'], 'json_schema')
        self.assertIn(f'{self.rice.pk}: Fried Rice', kwargs['messages'][0]['content'][1]['text'])

    def test_refusal_becomes_a_friendly_error(self):
        with self.assertRaises(ai.PhotoAssistError):
            ai.analyze(b'jpeg', [self.rice], client=self.fake_client({}, stop_reason='refusal'))

    @override_settings(ANTHROPIC_API_KEY='')
    def test_endpoint_is_off_without_a_key(self):
        response = self.client.post('/api/plates/analyze-photo/', {'menu': self.first_menu.pk, 'photo': photo_file()},
                                    format='multipart')
        self.assertEqual(response.status_code, 503)


class PhotoAssistThrottleTests(PlateFixture):
    @override_settings(ANTHROPIC_API_KEY='test-key')
    def test_daily_limit(self):
        from django.core.cache import cache
        from plates.api import PhotoAssistThrottle
        cache.clear()
        with mock.patch.object(PhotoAssistThrottle, 'get_rate', return_value='2/day'), \
                mock.patch('plates.ai.analyze', return_value={'items': [], 'note': ''}):
            codes = [self.client.post('/api/plates/analyze-photo/', {'menu': self.first_menu.pk, 'photo': photo_file()},
                                      format='multipart').status_code for _ in range(3)]
        self.assertEqual(codes, [200, 200, 429])
