"""Create simulated students (reviews, surveys, plates, saves) for demos and evaluation.

Every simulated account has User.is_synthetic = True. Their reviews count less in the
recommender (settings.RECOMMENDER['SYNTHETIC_WEIGHT']) and fade with age like every review,
so real reviews phase them out. Remove everything with --clear.

How procedural students rate: each student has hidden tastes (favorite cuisines, spice
tolerance, liking for protein-heavy food, and 3 "unnamed" taste dimensions that the survey
does not capture). Each dish has a shared quality level and its own position on those
3 dimensions. A rating is

    3.2 + dish quality + cuisine match + spice/protein effects + (student · dish taste) + noise

rounded to half stars. The unnamed dimensions are what only collaborative signals (similar
dishes / similar students) can learn, which is what the evaluation measures.

Hand-written profiles (for example, written by AI agents) can be loaded with --profiles FILE:

    {"profiles": [{"username": "maria_k",
                   "survey": {"favorite_cuisines": ["Mexican"], "spice_preference": "hot",
                              "dietary_restrictions": [], "allergies": [], "meal_priorities": ["taste"]},
                   "reviews": [{"dish": "Orange Chicken", "hall": "North", "score": 4.5,
                                "comment": "Crispy today", "date": "2026-10-02"}]}]}

Dish names are matched case-insensitively; "hall" (North/South) is optional.
"""
import json
import math
import random
from collections import Counter, defaultdict
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from dining.catalog import text
from dining.menu_dates import CAMPUS_ZONE
from dining.models import Dish, Menu, MenuItem
from feedback.models import Review
from plates.models import Plate, PlateItem, PlateSave
from recommendations.features import CUISINE_WORDS, dish_features, is_staple_station
from recommendations.services import paused_updates, rebuild_correlations
from users.models import Survey

User = get_user_model()
CUISINES = list(CUISINE_WORDS)
SPICE = ['any', 'none', 'mild', 'medium', 'hot']
LATENT = 3


def half_star(value):
    return Decimal(str(max(0.5, min(5.0, round(value * 2) / 2))))


def weighted_sample(rng, items, weights, k):
    """k items without replacement, chance proportional to weight (Efraimidis–Spirakis)."""
    keyed = sorted(((rng.random() ** (1 / w), item) for item, w in zip(items, weights) if w > 0), reverse=True)
    return [item for _, item in keyed[:k]]


class Command(BaseCommand):
    help = 'Create (or --clear) simulated students with reviews, surveys, plates, and saves.'

    def add_arguments(self, parser):
        parser.add_argument('--students', type=int, default=200)
        parser.add_argument('--seed', type=int, default=30246)
        parser.add_argument('--profiles', help='JSON file of hand-written synthetic profiles to load instead.')
        parser.add_argument('--clear', action='store_true', help='Delete all synthetic students and their data.')

    def handle(self, *args, **options):
        if options['clear']:
            with paused_updates():
                deleted = User.objects.filter(is_synthetic=True).delete()[1].get('users.User', 0)
            pairs = rebuild_correlations()
            self.stdout.write(self.style.SUCCESS(f'Removed {deleted} synthetic students; rebuilt {pairs} dish pairs.'))
            return
        with paused_updates(), transaction.atomic():
            if options['profiles']:
                created = self.load_profiles(options['profiles'])
            else:
                created = self.generate(options['students'], random.Random(options['seed']))
        pairs = rebuild_correlations()
        self.stdout.write(self.style.SUCCESS(f'{created}; rebuilt {pairs} dish pairs.'))

    # --- helpers ---------------------------------------------------------------------

    def new_user(self, username):
        base, suffix = username, 1
        while User.objects.filter(username=username).exists():
            suffix += 1
            username = f'{base}_{suffix}'
        user = User(username=username, email=f'{username}@synthetic.forkcast.invalid', is_synthetic=True)
        user.set_unusable_password()
        user.save()
        return user

    def backdate(self, model, ids_and_times, fields=('created_at', 'updated_at')):
        """auto_now fields ignore explicit values on insert, so spread dates afterwards."""
        rows = list(model.objects.filter(pk__in=[pk for pk, _ in ids_and_times]))
        times = dict(ids_and_times)
        for row in rows:
            for field in fields:
                setattr(row, field, times[row.pk])
        model.objects.bulk_update(rows, list(fields), batch_size=500)

    def moment(self, day, rng):
        local = datetime.combine(day, time(11 + rng.randrange(10), rng.randrange(60)), tzinfo=CAMPUS_ZONE)
        return min(local, timezone.now())

    # --- procedural students ---------------------------------------------------------------

    def generate(self, count, rng):
        today = timezone.localdate()
        items = MenuItem.objects.filter(menu__date__lte=today).values_list(
            'dish_id', 'dish__name_key', 'station', 'menu_id', 'menu__date', 'menu__meal', 'menu__dining_hall__hall_id')
        days_served = defaultdict(set)
        dish_days = Counter()
        menus = defaultdict(list)
        menu_info = {}
        for dish_id, family, station, menu_id, day, meal, hall in items:
            if is_staple_station(station) or not family:
                continue
            days_served[family].add(day)
            dish_days[dish_id] += 1
            if meal in ('Lunch', 'Dinner'):
                menus[menu_id].append((dish_id, family))
                menu_info[menu_id] = (day, hall)
        families = [f for f, days in days_served.items() if len(days) >= 2]
        if not families:
            raise CommandError('No menu history to rate. Import dining data first.')
        best = {}
        for dish_id, family in ((d, f) for m in menus.values() for d, f in m):
            if dish_days[dish_id] > dish_days.get(best.get(family), 0):
                best[family] = dish_id
        dishes = {d.pk: d for d in Dish.objects.filter(pk__in=best.values()).defer('source_food_json')}
        info = {}
        for family in families:
            dish = dishes.get(best.get(family))
            if dish is None:
                continue
            info[family] = {'dish': dish, 'features': dish_features(dish), 'served': len(days_served[family]),
                            'quality': rng.gauss(0, 0.5), 'taste': [rng.gauss(0, 0.6) for _ in range(LATENT)]}
        families = list(info)

        students, reviews, review_times, plates_made = [], [], [], 0
        all_plates = []
        for number in range(1, count + 1):
            user = self.new_user(f'sim_student_{number:03d}')
            traits = {
                'cuisines': set(rng.sample(CUISINES, rng.choice([1, 1, 2, 2, 3]))),
                'spice': rng.choice(SPICE),
                'protein': rng.random() < 0.3,
                'vegetarian': rng.random() < 0.08,
                'taste': [rng.gauss(0, 0.7) for _ in range(LATENT)],
                'hall': rng.choice(['58415', '58414']),
            }

            def affinity(family):
                d = info[family]
                f = d['features']
                value = d['quality'] + 0.7 * bool(f['cuisines'] & traits['cuisines'])
                if f['spicy']:
                    value += {'none': -1.0, 'mild': -0.3, 'medium': 0.2, 'hot': 0.5}.get(traits['spice'], 0)
                if traits['protein'] and (f['protein_density'] or 0) >= 8:
                    value += 0.5
                return value + sum(a * b for a, b in zip(traits['taste'], d['taste']))

            allowed = [f for f in families if not traits['vegetarian'] or info[f]['features']['vegetarian']]
            # People mostly rate what they eat, and they eat what they like and what is served often.
            weights = [info[f]['served'] * math.exp(0.6 * affinity(f)) for f in allowed]
            for family in weighted_sample(rng, allowed, weights, rng.randint(15, 60)):
                score = half_star(3.2 + affinity(family) + rng.gauss(0, 0.45))
                reviews.append(Review(student=user, dish=info[family]['dish'], score=score))
                review_times.append(self.moment(today - timedelta(days=rng.randrange(1, 90)), rng))
            # Survey answers mostly match the hidden tastes, but not perfectly.
            stated = {c for c in traits['cuisines'] if rng.random() < 0.85}
            Survey.objects.create(
                student=user, favorite_cuisines=sorted(stated), spice_preference=traits['spice'],
                dietary_restrictions=['vegetarian'] if traits['vegetarian'] else [],
                meal_priorities=(['protein'] if traits['protein'] else []) + ['taste'])
            # A few plates per student, mostly at their usual dining hall.
            home_menus = [m for m, (_, hall) in menu_info.items() if hall == traits['hall'] or rng.random() < 0.3]
            for menu_id in rng.sample(home_menus, min(len(home_menus), rng.choice([0, 1, 2, 3, 4]))):
                options = [(d, f) for d, f in dict(menus[menu_id]).items() if f in info and f in allowed]
                if len(options) < 2:
                    continue
                ranked = sorted(options, key=lambda o: affinity(o[1]) + rng.gauss(0, 0.8), reverse=True)
                chosen = ranked[:rng.randint(2, min(4, len(ranked)))]
                plate = Plate.objects.create(
                    student=user, menu_id=menu_id,
                    rating=half_star(3.2 + sum(affinity(f) for _, f in chosen) / len(chosen) + rng.gauss(0, 0.4)))
                PlateItem.objects.bulk_create([PlateItem(plate=plate, dish_id=d, servings=Decimal(rng.choice(['1', '1', '1', '1.5', '2'])))
                                               for d, _ in chosen])
                all_plates.append((plate.pk, self.moment(menu_info[menu_id][0], rng), [f for _, f in chosen]))
                plates_made += 1
            students.append((user, affinity))

        created = Review.objects.bulk_create(reviews, batch_size=500)
        self.backdate(Review, [(r.pk, t) for r, t in zip(created, review_times)])
        self.backdate(Plate, [(pk, t) for pk, t, _ in all_plates])
        saves = []
        for user, affinity in students:
            liked = sorted(all_plates, key=lambda p: sum(affinity(f) for f in p[2]) / len(p[2]) + rng.gauss(0, 0.7), reverse=True)
            saves += [PlateSave(student=user, plate_id=pk) for pk, _, _ in liked[:rng.choice([0, 1, 2, 3, 4])]]
        PlateSave.objects.bulk_create(saves, ignore_conflicts=True)
        return (f'Created {len(students)} synthetic students, {len(created)} reviews, '
                f'{plates_made} plates, {len(saves)} saves')

    # --- hand-written profiles -------------------------------------------------------------

    def load_profiles(self, path):
        with open(path, encoding='utf-8') as source:
            profiles = json.load(source).get('profiles', [])
        by_name = defaultdict(list)
        for dish_id, family, hall in MenuItem.objects.values_list('dish_id', 'dish__name_key', 'menu__dining_hall__name').distinct():
            by_name[family].append((hall, dish_id))
        users = reviews = skipped = 0
        for profile in profiles:
            user = self.new_user(text(profile.get('username') or f'profile_{users + 1}').replace(' ', '_')[:140])
            users += 1
            survey = profile.get('survey') or {}
            Survey.objects.create(student=user, **{k: survey[k] for k in (
                'dietary_restrictions', 'favorite_cuisines', 'allergies', 'disliked_ingredients',
                'spice_preference', 'meal_priorities', 'other_preferences') if k in survey})
            rows, times, seen = [], [], set()
            for entry in profile.get('reviews', []):
                matches = by_name.get(text(entry.get('dish')), [])
                hall = text(entry.get('hall'))
                matches = [m for m in matches if not hall or text(m[0]).startswith(hall)] or matches
                if not matches or matches[0][1] in seen:
                    skipped += 1
                    continue
                seen.add(matches[0][1])
                rows.append(Review(student=user, dish_id=matches[0][1], score=half_star(float(entry['score'])),
                                   comment=entry.get('comment', '')[:4000]))
                day = entry.get('date')
                times.append(datetime.combine(datetime.fromisoformat(day).date(), time(12), tzinfo=CAMPUS_ZONE)
                             if day else timezone.now())
            created = Review.objects.bulk_create(rows)
            self.backdate(Review, [(r.pk, t) for r, t in zip(created, times)])
            reviews += len(created)
        return f'Loaded {users} profiles with {reviews} reviews ({skipped} unknown or repeated dishes skipped)'
