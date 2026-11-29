from datetime import date, timedelta
from decimal import Decimal

from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from dining.models import DiningHall, Dish, Menu, MenuItem
from feedback.models import Review
from recommendations.engine import FIELDS, EPOCH, Ratings, build_sums, correlation, growth_weight
from recommendations.models import DishCorrelation
from recommendations.services import load_ratings, rebuild_correlations
from users.models import Survey, User


def stored_sums():
    return {(r.key_a, r.key_b): [getattr(r, f) for f in FIELDS] for r in DishCorrelation.objects.all()}


class CorrelationMathTests(TestCase):
    def test_perfect_agreement_is_shrunk_by_rater_count(self):
        t = EPOCH
        rows = [(u, 'a', s, t, False) for u, s in [(1, 1), (2, 3), (3, 5)]] + \
               [(u, 'b', s, t, False) for u, s in [(1, 2), (2, 3), (3, 4)]]
        sums = build_sums(Ratings(rows))
        # Perfectly correlated, but only 3 shared raters: 1 × 3 / (3 + 10)
        self.assertAlmostEqual(correlation(*sums[('a', 'b')]), 3 / 13)

    def test_too_few_shared_raters_means_no_correlation(self):
        t = EPOCH
        rows = [(1, 'a', 5, t, False), (1, 'b', 5, t, False), (2, 'a', 1, t, False), (2, 'b', 1, t, False)]
        self.assertEqual(correlation(*build_sums(Ratings(rows))[('a', 'b')]), 0)

    @override_settings(RECOMMENDER={'HALF_LIFE_DAYS': 60, 'SYNTHETIC_WEIGHT': 0.5})
    def test_reviews_fade_with_age_and_synthetic_reviews_count_less(self):
        now = EPOCH + timedelta(days=120)
        self.assertAlmostEqual(growth_weight(now - timedelta(days=60)) / growth_weight(now), 0.5)
        self.assertAlmostEqual(growth_weight(now, synthetic=True) / growth_weight(now), 0.5)
        # An old synthetic 1★ and a new real 5★: the dish average leans strongly to the real one.
        rows = [(1, 'a', 1, now - timedelta(days=120), True), (2, 'a', 5, now, False)]
        ratings = Ratings(rows)
        raw = sum(s * w for s, w in ratings.by_family['a'].values()) / sum(w for _, w in ratings.by_family['a'].values())
        self.assertGreater(raw, 4.5)  # weights 1/8 and 1 → (1/8 + 5) / (9/8) ≈ 4.56


class IncrementalUpdateTests(TestCase):
    def setUp(self):
        self.dishes = [Dish.objects.create(food_version_id=f'v{i}', food_id=str(i), name=f'Dish {i}') for i in range(5)]
        self.users = [User.objects.create_user(email=f's{i}@nd.edu', username=f's{i}', password='x') for i in range(4)]

    def test_signals_keep_sums_equal_to_full_rebuild(self):
        scores = [[5, 4, 1, 2, 3], [4, 4, 2, 1, 5], [1, 2, 5, 4, 3], [2, 1, 4, 5, 1]]
        for user, row in zip(self.users, scores):
            for dish, score in zip(self.dishes, row):
                Review.objects.create(student=user, dish=dish, score=Decimal(score))
        review = Review.objects.get(student=self.users[0], dish=self.dishes[0])
        review.score = Decimal('2.5')
        review.save()
        Review.objects.filter(student=self.users[1], dish=self.dishes[2]).first().delete()
        incremental = stored_sums()
        rebuild_correlations()
        rebuilt = stored_sums()
        self.assertEqual(incremental.keys(), rebuilt.keys())
        for key in rebuilt:
            for a, b in zip(incremental[key], rebuilt[key]):
                self.assertAlmostEqual(a, b, places=6)

    def test_removing_the_only_shared_rater_deletes_the_pair(self):
        Review.objects.create(student=self.users[0], dish=self.dishes[0], score=Decimal(4))
        Review.objects.create(student=self.users[0], dish=self.dishes[1], score=Decimal(3))
        self.assertEqual(DishCorrelation.objects.count(), 1)
        Review.objects.filter(dish=self.dishes[1]).delete()
        self.assertEqual(DishCorrelation.objects.count(), 0)

    def test_versions_of_one_recipe_share_a_family(self):
        twin = Dish.objects.create(food_version_id='v-twin', food_id='99', name='  dish 0 ')
        self.assertEqual(twin.name_key, self.dishes[0].name_key)
        Review.objects.create(student=self.users[0], dish=self.dishes[0], score=Decimal(4))
        Review.objects.create(student=self.users[0], dish=twin, score=Decimal(2))
        self.assertAlmostEqual(load_ratings().by_user[self.users[0].pk]['dish 0'][0], 3.0, places=3)


class RecommendationEndpointTests(TestCase):
    def setUp(self):
        hall = DiningHall.objects.create(hall_id='58415', name='North Dining Hall')
        self.day = date(2026, 10, 20)
        menu = Menu.objects.create(date=self.day, dining_hall=hall, meal_id='28863', meal='Dinner')
        self.curry = Dish.objects.create(food_version_id='c', food_id='1', name='Chicken Tikka Masala', calories=400, g_protein=30)
        self.tacos = Dish.objects.create(food_version_id='t', food_id='2', name='Beef Tacos', diet_and_allergen_labels=['Wheat'])
        self.salsa = Dish.objects.create(food_version_id='s', food_id='3', name='Salsa Verde')
        self.lettuce = Dish.objects.create(food_version_id='l', food_id='4', name='Romaine')
        for i, (dish, station) in enumerate([(self.curry, 'Global Compass'), (self.tacos, 'La Mesa'),
                                             (self.salsa, 'La Mesa'), (self.lettuce, 'Salad Bar')]):
            MenuItem.objects.create(menu=menu, dish=dish, menu_item_id=str(i), station=station, station_id=station)
        self.user = User.objects.create_user(email='me@nd.edu', username='me', password='x')
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def get(self):
        return self.client.get('/api/recommendations/', {'date': self.day.isoformat()}, HTTP_HOST='localhost').data

    def test_survey_only_user_gets_cuisine_reason_and_no_staples_or_components(self):
        Survey.objects.create(student=self.user, favorite_cuisines=['Indian'])
        data = self.get()
        names = [d['name'] for d in data['results']]
        self.assertEqual(names[0], 'Chicken Tikka Masala')
        self.assertIn('Indian', data['results'][0]['reason'])
        self.assertNotIn('Salsa Verde', names)
        self.assertNotIn('Romaine', names)

    def test_allergy_is_a_hard_filter(self):
        Survey.objects.create(student=self.user, allergies=['Wheat'])
        self.assertNotIn('Beef Tacos', [d['name'] for d in self.get()['results']])

    def test_low_own_rating_is_excluded(self):
        Review.objects.create(student=self.user, dish=self.curry, score=Decimal(1))
        self.assertNotIn('Chicken Tikka Masala', [d['name'] for d in self.get()['results']])

    def test_requires_sign_in(self):
        self.assertEqual(APIClient().get('/api/recommendations/', HTTP_HOST='localhost').status_code, 403)
