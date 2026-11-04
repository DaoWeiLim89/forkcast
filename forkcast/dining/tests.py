import io
import json
from datetime import date
from pathlib import Path
import tempfile
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from dining.management.commands.refresh_menus import apply_snapshots
from dining.models import Dish, DiningHall, Menu, MenuItem
from dining.nutrislice import collect_menus, food_values
from feedback.models import Review
from users.models import User


TODAY = date(2026, 11, 3)


def source_food(**changes):
    return {'id': 42, 'name': '1% Chocolate Milk', 'ingredients': 'Milk, cocoa',
            'serving_size_info': {'serving_size_amount': '1', 'serving_size_unit': 'cups'},
            'rounded_nutrition_info': {'calories': 148}, 'has_nutrition_info': True, **changes}


def source_day(day=TODAY, food=None, empty=False, unpublished=False):
    return {'date': str(day), 'has_unpublished_menus': unpublished,
            'menu_items': [] if empty else [
                {'id': 1, 'is_station_header': True, 'station_id': 5, 'text': 'Milk'},
                {'id': 2, 'station_id': 5, 'food': food or source_food()},
            ]}


def collect(response, end=TODAY):
    with patch.dict('dining.nutrislice.HALLS', {'58415': 'North Dining Hall'}, clear=True), \
         patch.dict('dining.nutrislice.MEALS', {'28583': 'Lunch'}, clear=True):
        return collect_menus(TODAY, end, today=TODAY, request_delay=0, fetch=lambda url: response)


class BrowseDishesTests(TestCase):
    def test_halls_stay_separate_while_matching_revisions_within_a_hall_collapse(self):
        north = DiningHall.objects.create(hall_id='58415', name='North Dining Hall')
        south = DiningHall.objects.create(hall_id='58414', name='South Dining Hall')
        menus = {hall.pk: Menu.objects.create(dining_hall=hall, date=TODAY, meal_id='28583', meal='Lunch')
                 for hall in (north, south)}
        for version, source in [('north', '2265923'), ('south', '2326880'), ('metadata-revision', '2265923')]:
            dish = Dish.objects.create(food_version_id=version, food_id=source, name='1% Chocolate Milk',
                                ingredients='Milk, cocoa', calories=148, serving_size_amount=1,
                                serving_size_unit='cups', diet_and_allergen_labels=['Dairy'])
            hall = south if version == 'south' else north
            MenuItem.objects.create(menu=menus[hall.pk], dish=dish, menu_item_id=version, station_id='milk')
        response = self.client.get('/api/dishes/?q=chocolate').json()
        self.assertEqual(response['count'], 2)
        self.assertEqual([dish['display_name'] for dish in response['results']],
                         ['North · 1% Chocolate Milk', 'South · 1% Chocolate Milk'])
        self.assertNotEqual(response['results'][0]['id'], response['results'][1]['id'])
        self.assertEqual(len(self.client.get('/api/dishes/?q=chocolate&offset=1').json()['results']), 1)
        self.assertEqual(self.client.get('/api/dishes/?q=chocolate&offset=2').json()['results'], [])
        search = self.client.get('/api/dishes/', {'q': 'South · 1% Chocolate Milk'}).json()
        self.assertEqual(search['count'], 1)
        self.assertEqual(search['results'][0]['food_id'], '2326880')
        self.assertEqual(Dish.objects.count(), 3)

    def test_distinct_source_foods_are_not_merged_even_with_matching_facts(self):
        for source in ('recipe-a', 'recipe-b'):
            Dish.objects.create(food_version_id=source, food_id=source, name='Sandwich', calories=400)
        self.assertEqual(self.client.get('/api/dishes/').json()['count'], 2)

    def test_detail_reviews_and_ratings_keep_their_hall_identity(self):
        user = User.objects.create_user(email='hall@example.com', username='hall', password='test-password')
        for source, hall_id, name, score in [('north', '58415', 'North Dining Hall', 5),
                                             ('south', '58414', 'South Dining Hall', 2)]:
            hall = DiningHall.objects.create(hall_id=hall_id, name=name)
            dish = Dish.objects.create(food_version_id=source, food_id=source, name='Sandwich', calories=400)
            for day in [TODAY, date(2026, 11, 4)]:
                menu = Menu.objects.create(dining_hall=hall, date=day, meal_id='28583', meal='Lunch')
                MenuItem.objects.create(menu=menu, dish=dish, menu_item_id=source, station_id='deli')
            Review.objects.create(student=user, dish=dish, score=score)
        rows = self.client.get('/api/dishes/?q=sandwich').json()['results']
        self.assertEqual([row['rating_count'] for row in rows], [1, 1])
        self.assertEqual([row['average_rating'] for row in rows], [5, 2])
        self.assertEqual(self.client.get(f'/api/dishes/{rows[0]["id"]}/').json()['display_name'], 'North · Sandwich')
        self.assertEqual(self.client.get(f'/api/dishes/{rows[1]["id"]}/').json()['display_name'], 'South · Sandwich')
        reviews = self.client.get('/api/reviews/').json()['reviews']
        self.assertEqual({review['dish_name'] for review in reviews}, {'North · Sandwich', 'South · Sandwich'})

    def test_hall_can_be_identified_for_a_source_version_without_menu_items(self):
        Dish.objects.create(food_version_id='old', food_id='42', name='Milk', calories=148,
                            source_food_json={'synced_id': 'SDH.0502922'})
        row = self.client.get('/api/dishes/?q=south+milk').json()['results'][0]
        self.assertEqual(row['display_name'], 'South · Milk')

    def test_real_portions_nutrition_ingredients_and_allergens_remain_distinct(self):
        base = {'food_id': '42', 'name': 'Milk', 'calories': 148,
                'serving_size_amount': 1, 'serving_size_unit': 'cups', 'ingredients': 'Milk'}
        for index, changes in enumerate([{}, {'serving_size_unit': 'oz'}, {'calories': 90},
                                         {'ingredients': 'Milk, cocoa'}, {'diet_and_allergen_labels': ['Dairy']}]):
            Dish.objects.create(food_version_id=f'v{index}', **(base | changes))
        self.assertEqual(self.client.get('/api/dishes/?q=milk').json()['count'], 5)

    def test_unknown_food_facts_do_not_merge_different_source_ids(self):
        for index in range(2):
            Dish.objects.create(food_version_id=f'v{index}', food_id=str(index), name='Unknown recipe')
        self.assertEqual(self.client.get('/api/dishes/').json()['count'], 2)


class RefreshTests(TestCase):
    def test_refresh_is_repeatable_and_replaces_a_changed_menu_without_deleting_reviews(self):
        foods, snapshots = collect({'days': [source_day()]})
        apply_snapshots(foods, snapshots)
        old = Dish.objects.get()
        user = User.objects.create_user(email='refresh@example.com', username='refresh', password='test-password')
        review = Review.objects.create(student=user, dish=old, score=4)
        apply_snapshots(foods, snapshots)
        self.assertEqual(Menu.objects.count(), 1)
        self.assertEqual(MenuItem.objects.count(), 1)
        self.assertEqual(Dish.objects.count(), 1)
        changed = source_food(rounded_nutrition_info={'calories': 150})
        foods, snapshots = collect({'days': [source_day(food=changed)]})
        apply_snapshots(foods, snapshots)
        self.assertEqual(MenuItem.objects.count(), 1)
        self.assertEqual(MenuItem.objects.get().dish.calories, 150)
        self.assertEqual(Dish.objects.count(), 2)
        review.refresh_from_db()
        self.assertEqual(review.dish_id, old.pk)
        self.assertEqual(review.score, 4)

    def test_empty_future_days_do_not_extend_available_date_range(self):
        apply_snapshots(*collect({'days': [source_day()]}))
        future = date(2026, 11, 5)
        apply_snapshots(*collect({'days': [source_day(day=future, empty=True)]}, end=future))
        self.assertEqual(Menu.objects.count(), 1)
        self.assertEqual(self.client.get('/api/dining/metadata/').json()['last_date'], str(TODAY))

    def test_unpublished_or_missing_day_preserves_existing_menu(self):
        apply_snapshots(*collect({'days': [source_day()]}))
        for response in [{'days': []}, {'days': [source_day(empty=True, unpublished=True)]}]:
            apply_snapshots(*collect(response))
            self.assertEqual(MenuItem.objects.count(), 1)

    def test_explicit_published_empty_day_removes_only_its_menu_items(self):
        apply_snapshots(*collect({'days': [source_day()]}))
        apply_snapshots(*collect({'days': [source_day(empty=True)]}))
        self.assertEqual(MenuItem.objects.count(), 0)
        self.assertEqual(Dish.objects.count(), 1)

    def test_database_write_failure_rolls_back_replacements(self):
        apply_snapshots(*collect({'days': [source_day()]}))
        old_id = MenuItem.objects.get().pk
        changed = collect({'days': [source_day(food=source_food(rounded_nutrition_info={'calories': 200}))]})
        with patch('dining.management.commands.refresh_menus.MenuItem.objects.bulk_create', side_effect=RuntimeError('write failed')):
            with self.assertRaisesRegex(RuntimeError, 'write failed'):
                apply_snapshots(*changed)
        self.assertEqual(MenuItem.objects.get().pk, old_id)
        self.assertEqual(Dish.objects.count(), 1)

    def test_network_failure_does_not_write_to_database(self):
        apply_snapshots(*collect({'days': [source_day()]}))
        with tempfile.TemporaryDirectory() as directory, \
             patch('dining.management.commands.refresh_menus.collect_menus', side_effect=URLError('source down')):
            with self.assertRaisesRegex(CommandError, 'existing menus were preserved'):
                call_command('refresh_menus', lock_file=Path(directory) / 'lock', stdout=io.StringIO())
        self.assertEqual(MenuItem.objects.count(), 1)

    def test_dry_run_leaves_database_unchanged(self):
        with tempfile.TemporaryDirectory() as directory, \
             patch('dining.management.commands.refresh_menus.collect_menus', return_value=collect({'days': [source_day()]})):
            output = io.StringIO()
            call_command('refresh_menus', dry_run=True, lock_file=Path(directory) / 'lock', stdout=output)
        self.assertEqual(Dish.objects.count(), 0)
        self.assertIn('Database unchanged', output.getvalue())

    def test_future_week_404_is_unpublished_but_current_week_errors_propagate(self):
        def fetch(url):
            if url.endswith('/2026/11/1'):
                return {'days': [source_day()]}
            raise HTTPError(url, 404, 'Not published', None, None)
        with patch.dict('dining.nutrislice.HALLS', {'1': 'Hall'}, clear=True), \
             patch.dict('dining.nutrislice.MEALS', {'2': 'Lunch'}, clear=True):
            foods, snapshots = collect_menus(TODAY, date(2026, 11, 15), today=TODAY, request_delay=0, fetch=fetch)
            self.assertEqual(len(snapshots), 1)
            with self.assertRaises(HTTPError):
                collect_menus(TODAY, TODAY, today=TODAY, request_delay=0,
                              fetch=lambda url: (_ for _ in ()).throw(HTTPError(url, 404, 'Missing', None, None)))

    def test_bad_or_duplicate_source_days_are_rejected(self):
        for response in [{}, {'days': [source_day(), source_day()]},
                         {'days': [source_day(day=date(2026, 12, 1))]},
                         {'days': [{'date': str(TODAY)}]}]:
            with self.assertRaises((ValueError, KeyError)):
                collect(response)

    def test_food_version_hash_matches_existing_archive_convention(self):
        import hashlib
        food = source_food()
        self.assertEqual(food_values(food)['food_version_id'], hashlib.sha256(json.dumps(food, sort_keys=True).encode()).hexdigest())


class MenuDateTests(TestCase):
    def test_future_menus_do_not_become_the_default(self):
        for day in [TODAY, date(2026, 11, 6)]:
            apply_snapshots(*collect({'days': [source_day(day=day)]}, end=day))
        with patch('dining.menu_dates.campus_today', return_value=TODAY):
            metadata = self.client.get('/api/dining/metadata/').json()
            self.assertEqual(metadata['default_date'], str(TODAY))
            self.assertEqual(metadata['last_date'], '2026-11-06')
            self.assertEqual(self.client.get('/api/menus/').json()['menus'][0]['date'], str(TODAY))


class TimerInstallTests(TestCase):
    def test_timer_uses_current_interpreter_settings_and_campus_timezone(self):
        import sys
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            env = root / 'private.env'
            env.write_text('SECRET_KEY=not-a-real-secret\n')
            with patch('dining.management.commands.install_menu_refresh.subprocess.run') as run:
                call_command('install_menu_refresh', environment_file=env, unit_directory=root / 'units',
                             enable=True, stdout=io.StringIO())
            service = (root / 'units' / 'forkcast-menu-refresh.service').read_text()
            timer = (root / 'units' / 'forkcast-menu-refresh.timer').read_text()
            self.assertIn(sys.executable, service)
            self.assertIn(str(env), service)
            self.assertNotIn('not-a-real-secret', service)
            self.assertIn('06,12,18:30:00 America/Indiana/Indianapolis', timer)
            self.assertIn('Persistent=true', timer)
            self.assertEqual(run.call_count, 2)

    def test_missing_persistent_environment_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(CommandError, 'persistent .env'):
                call_command('install_menu_refresh', environment_file=Path(directory) / 'missing',
                             unit_directory=Path(directory) / 'units', stdout=io.StringIO())
