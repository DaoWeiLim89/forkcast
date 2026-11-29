"""Offline check of the recommender: hide some ratings, predict them, compare with simple baselines.

Two measurements, each explained in its output:
* Prediction error (RMSE, in stars) on the hidden ratings. Lower is better.
* Hit rate@10: put one hidden dish the student liked (≥ 4★) among 99 random dishes they never
  rated, rank all 100, and count a hit if the liked dish lands in the top 10. Random ordering
  scores about 10%.

On synthetic students this measures whether the engine recovers tastes we built into the
data generator, not real-world accuracy. Re-run it once real ratings exist.
"""
import math
import random
from collections import defaultdict

from django.core.management.base import BaseCommand

from dining.models import Dish
from recommendations.engine import Ratings, Recommender, build_sums, correlations_from_sums
from recommendations.features import dish_features
from recommendations.services import review_rows
from users.models import Survey


class Command(BaseCommand):
    help = 'Hold out ratings and measure how well the recommender predicts them.'

    def add_arguments(self, parser):
        parser.add_argument('--holdout', type=float, default=0.2, help='Share of each student’s ratings to hide.')
        parser.add_argument('--min-ratings', type=int, default=10)
        parser.add_argument('--students', type=int, default=0, help='Evaluate at most this many students (0 = all).')
        parser.add_argument('--seed', type=int, default=7)

    def handle(self, *args, **options):
        rng = random.Random(options['seed'])
        rows = list(review_rows())
        by_user = defaultdict(list)
        for row in rows:
            by_user[row[0]].append(row)
        eligible = [u for u, r in by_user.items() if len(r) >= options['min_ratings']]
        if options['students']:
            eligible = rng.sample(eligible, min(len(eligible), options['students']))
        hidden, train = [], []
        chosen = set(eligible)
        for user, user_rows in by_user.items():
            if user in chosen:
                user_rows = user_rows[:]
                rng.shuffle(user_rows)
                cut = max(1, int(len(user_rows) * options['holdout']))
                hidden += user_rows[:cut]
                train += user_rows[cut:]
            else:
                train += user_rows
        if not hidden:
            self.stdout.write('Not enough rated students to evaluate. Try `manage.py seed_synthetic` first.')
            return
        ratings = Ratings(train)
        recommender = Recommender(ratings, correlations_from_sums(build_sums(ratings)),
                                  {s.student_id: s for s in Survey.objects.all()})
        surveys = recommender.surveys
        families = {r[1] for r in rows}
        features = {}
        for dish in Dish.objects.filter(name_key__in=families).defer('source_food_json').order_by('pk'):
            features.setdefault(dish.name_key, dish_features(dish))

        def all_scores(user, family):
            score, signals, _ = recommender.predict(user, family, features[family], surveys.get(user))
            survey = signals['survey']
            return {'blended': score, 'survey only': survey,
                    'similar dishes only': signals['similar_dishes'] if signals['similar_dishes'] is not None else survey,
                    'similar students only': signals['similar_students'] if signals['similar_students'] is not None else survey,
                    'dish average (baseline)': ratings.family_mean(family)[0],
                    'student average (baseline)': ratings.user_mean.get(user, ratings.global_mean)}

        errors = defaultdict(list)
        coverage = defaultdict(int)
        for user, family, score, *_ in hidden:
            if family not in features:
                continue
            predictions = all_scores(user, family)
            for method, value in predictions.items():
                errors[method].append((value - float(score)) ** 2)
            _, signals, _ = recommender.predict(user, family, features[family], surveys.get(user))
            coverage['similar dishes'] += signals['similar_dishes'] is not None
            coverage['similar students'] += signals['similar_students'] is not None

        popular = sorted(f for f in ratings.by_family if f in features)
        hits = defaultdict(int)
        trials = 0
        rated = {u: {r[1] for r in user_rows} for u, user_rows in by_user.items()}
        for user, family, score, *_ in hidden:
            if float(score) < 4 or family not in features:
                continue
            pool = [f for f in popular if f not in rated[user]]
            if len(pool) < 99:
                continue
            candidates = rng.sample(pool, 99) + [family]
            scored = {f: all_scores(user, f) for f in candidates}
            trials += 1
            for method in scored[family]:
                order = sorted(candidates, key=lambda f: (-scored[f][method], rng.random()))
                hits[method] += family in order[:10]

        count = len(errors['blended'])
        self.stdout.write(f'Students evaluated: {len(eligible)} · hidden ratings: {count} · liked-dish ranking trials: {trials}\n')
        self.stdout.write('Prediction error on hidden ratings (RMSE, stars; lower is better):')
        for method, values in errors.items():
            self.stdout.write(f'  {method:28s} {math.sqrt(sum(values) / len(values)):.3f}')
        self.stdout.write('\nHit rate@10 (liked dish ranked in top 10 of 100; random ≈ 10%):')
        for method, value in hits.items():
            self.stdout.write(f'  {method:28s} {100 * value / max(trials, 1):5.1f}%')
        self.stdout.write(f'\nCoverage: similar-dish signal available for {100 * coverage["similar dishes"] / count:.0f}% '
                          f'of hidden ratings, similar-student signal for {100 * coverage["similar students"] / count:.0f}%.')
