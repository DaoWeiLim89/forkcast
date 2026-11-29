"""Forkcast recommendation engine (Advanced Function 1).

Three signals are blended into one predicted star rating per dish:

1. Survey score: the dish's average rating among students, adjusted for the user's
   survey answers (cuisines, spice, meal priorities). Works with zero rating history.
2. Dish-to-dish correlation: if students who rate dish A highly also rate dish B highly,
   the user's rating of A says something about B. Pair statistics are stored in
   DishCorrelation and updated incrementally (see `apply_user_change`).
3. Similar students: students whose past ratings resemble the user's; their opinion of
   a dish the user has not tried.

Dishes are compared by their *family* (Dish.name_key): every source version of a
recipe, in either hall, shares taste signals.

Diminishing review weight. Each review counts with weight

    weight = 2 ** (age_in_days / -HALF_LIFE_DAYS)   ×   SYNTHETIC_WEIGHT if synthetic

so a review loses half its influence every HALF_LIFE_DAYS, and seeded synthetic
reviews start at a discount. Every quantity below (weighted means, weighted correlation)
depends only on *ratios* of weights, so the stored correlation sums can use a weight that
grows with the review's date instead of one that shrinks with age. Both give the same
ratios, and the growing form never needs to be recomputed as time passes. Once real
reviews accumulate, the older synthetic ones are outweighed automatically.
"""
import math
from collections import defaultdict
from datetime import datetime, timezone as dt_timezone

from django.conf import settings

EPOCH = datetime(2026, 8, 1, tzinfo=dt_timezone.utc)
PAIR_SHRINK = 10      # correlation × n/(n + 10): few shared raters → pulled toward 0
MIN_PAIR_RATERS = 3   # ignore pairs fewer than 3 students rated
USER_SHRINK = 5       # same idea for student-to-student similarity
NEIGHBORS = 20        # most-similar dishes / students used per prediction
BLEND_K = 5           # collaborative share = ratings / (ratings + 5)
MEAN_PRIOR = 5        # dish averages are pulled toward the overall average by 5 pseudo-ratings
DEFAULT_MEAN = 3.5    # used when there are no ratings at all
EVIDENCE_PRIOR = 1.0  # a collaborative signal with total neighbor weight W is trusted W/(W + 1)


def config():
    values = getattr(settings, 'RECOMMENDER', {})
    return values.get('HALF_LIFE_DAYS', 60), values.get('SYNTHETIC_WEIGHT', 0.5)


def growth_weight(when, synthetic=False):
    """Weight that doubles every half-life after EPOCH (only ratios between weights matter)."""
    half_life, synthetic_weight = config()
    days = (when - EPOCH).total_seconds() / 86400
    return 2 ** (days / half_life) * (synthetic_weight if synthetic else 1.0)


# --- Ratings as plain data --------------------------------------------------------------

class Ratings:
    """`by_user[user][family] = (score, weight)`; one value per family (versions averaged)."""

    def __init__(self, rows):
        # rows: (user_id, family, score, timestamp, is_synthetic)
        grouped = defaultdict(lambda: defaultdict(list))
        for user, family, score, when, synthetic in rows:
            if family:
                grouped[user][family].append((float(score), growth_weight(when, synthetic)))
        self.by_user = {}
        for user, families in grouped.items():
            self.by_user[user] = {}
            for family, values in families.items():
                total = sum(w for _, w in values)
                self.by_user[user][family] = (sum(s * w for s, w in values) / total, max(w for _, w in values))
        self.by_family = defaultdict(dict)
        for user, families in self.by_user.items():
            for family, value in families.items():
                self.by_family[family][user] = value
        weights = [(s, w) for families in self.by_user.values() for s, w in families.values()]
        total = sum(w for _, w in weights)
        self.global_mean = sum(s * w for s, w in weights) / total if total else DEFAULT_MEAN
        self.user_mean = {user: weighted_mean(families.values()) for user, families in self.by_user.items()}

    def family_mean(self, family):
        """Average rating of a dish, pulled toward the overall average when it has few ratings."""
        raters = self.by_family.get(family, {})
        if not raters:
            return self.global_mean, 0
        top = max(w for _, w in raters.values())
        # Relative weights (newest rating = 1), so the prior counts as MEAN_PRIOR recent ratings.
        total = sum(w / top for _, w in raters.values())
        mean = sum(s * w / top for s, w in raters.values())
        return (mean + MEAN_PRIOR * self.global_mean) / (total + MEAN_PRIOR), len(raters)


def weighted_mean(values):
    values = list(values)
    total = sum(w for _, w in values)
    return sum(s * w for s, w in values) / total if total else DEFAULT_MEAN


# --- Pair statistics (stored in DishCorrelation) -----------------------------------------

FIELDS = ('n', 'w', 'w2', 'sx', 'sy', 'sxx', 'syy', 'sxy')


def pair_key(a, b):
    return (a, b) if a < b else (b, a)


def pair_contribution(a, b, value_a, value_b):
    """One student's contribution to the running sums of pair (a, b), a < b."""
    (x, wx), (y, wy) = value_a, value_b
    w = math.sqrt(wx * wy)  # a pair is as recent as the geometric mean of its two reviews
    return [1, w, w * w, w * x, w * y, w * x * x, w * y * y, w * x * y]


def build_sums(ratings):
    """Full recomputation of every pair's running sums (used by rebuild and evaluation)."""
    sums = {}
    for families in ratings.by_user.values():
        keys = sorted(families)
        for i, a in enumerate(keys):
            for b in keys[i + 1:]:
                add_into(sums, (a, b), pair_contribution(a, b, families[a], families[b]))
    return sums


def add_into(sums, key, contribution, sign=1):
    row = sums.setdefault(key, [0] * len(FIELDS))
    for i, value in enumerate(contribution):
        row[i] += sign * value


def correlation(n, w, w2, sx, sy, sxx, syy, sxy):
    """Weighted Pearson correlation from running sums, shrunk toward 0 for few raters."""
    if n < MIN_PAIR_RATERS or w <= 0:
        return 0.0
    mx, my = sx / w, sy / w
    cov = sxy / w - mx * my
    vx, vy = sxx / w - mx * mx, syy / w - my * my
    if vx <= 1e-9 or vy <= 1e-9:
        return 0.0  # someone gave every pairing the same score: no information
    rho = max(-1.0, min(1.0, cov / math.sqrt(vx * vy)))
    effective_n = w * w / w2  # equals n when all weights are equal; less when a few dominate
    return rho * effective_n / (effective_n + PAIR_SHRINK)


def correlations_from_sums(sums):
    result = {}
    for key, row in sums.items():
        rho = correlation(*row)
        if rho:
            result[key] = rho
    return result


def user_change_delta(before, after):
    """Sum changes when one student's family ratings go from `before` to `after`.

    Only pairs that involve a changed family are touched: O(student's ratings), not O(all).
    """
    changed = {f for f in set(before) | set(after) if before.get(f) != after.get(f)}
    delta = {}
    others = set(before) | set(after)
    for f in changed:
        for g in others - {f}:
            key = pair_key(f, g)
            if key in delta:
                continue
            a, b = key
            if a in before and b in before:
                add_into(delta, key, pair_contribution(a, b, before[a], before[b]), sign=-1)
            if a in after and b in after:
                add_into(delta, key, pair_contribution(a, b, after[a], after[b]))
    return delta


# --- Prediction ----------------------------------------------------------------------------

class Recommender:
    def __init__(self, ratings, correlations, surveys=None):
        self.ratings = ratings
        self.correlations = correlations  # {(a, b): shrunk correlation}
        self.surveys = surveys or {}
        self._similar = {}

    def survey_score(self, family, features, survey):
        base, count = self.ratings.family_mean(family)
        reasons = []
        if count >= 3 and base >= 4:
            reasons.append(f'Students rate this {base:.1f}★')
        if survey is None:
            return base, reasons
        adjust = 0.0
        matches = sorted(features['cuisines'] & set(survey.favorite_cuisines))
        if matches:
            adjust += 0.6 if len(matches) == 1 else 0.8
            reasons.insert(0, 'Matches your interest in ' + ', '.join(matches))
        if features['spicy']:
            adjust += {'none': -0.8, 'mild': -0.2, 'medium': 0.2, 'hot': 0.4}.get(survey.spice_preference, 0)
        priorities = set(survey.meal_priorities)
        if 'protein' in priorities and (features['protein_density'] or 0) >= 8:
            adjust += 0.3
            reasons.append('High in protein')
        if 'vegetables' in priorities and features['vegetarian']:
            adjust += 0.2
        return clip(base + adjust), reasons

    def item_score(self, user, family, profile, mean):
        """Correlation-weighted: how far above each similar dish's average the user rated it.

        Pearson correlation compares each dish with its own average, so the prediction does
        too: (this dish's average) + weighted average of (user's rating − that dish's average).
        Only positively correlated dishes are used; negative ones are mostly noise at this size.
        """
        neighbors = []
        for other, (score, _) in profile.items():
            if other == family:
                continue
            rho = self.correlations.get(pair_key(family, other))
            if rho and rho > 0:
                neighbors.append((rho, score - self.ratings.family_mean(other)[0], other, score))
        neighbors.sort(reverse=True)
        neighbors = neighbors[:NEIGHBORS]
        total = sum(n[0] for n in neighbors)
        if total < 0.1:
            return None, None
        # Weak or few neighbors: stay close to the dish's average (confidence = total / (total + 1)).
        deviation = sum(rho * d for rho, d, _, _ in neighbors) / total * total / (total + EVIDENCE_PRIOR)
        prediction = self.ratings.family_mean(family)[0] + deviation
        liked = [(rho, other) for rho, deviation, other, score in neighbors if rho > 0.15 and deviation >= 0.5]
        return clip(prediction), (max(liked)[1] if liked else None)

    def similar_students(self, user, profile, mean):
        if user in self._similar:
            return self._similar[user]
        own_cuisines = set(getattr(self.surveys.get(user), 'favorite_cuisines', []) or [])
        result = {}
        for other, families in self.ratings.by_user.items():
            if other == user:
                continue
            common = profile.keys() & families.keys()
            if len(common) < 3:
                continue
            other_mean = self.ratings.user_mean[other]
            a = [profile[f][0] - mean for f in common]
            b = [families[f][0] - other_mean for f in common]
            norm = math.sqrt(sum(x * x for x in a) * sum(y * y for y in b))
            if not norm:
                continue
            similarity = sum(x * y for x, y in zip(a, b)) / norm * len(common) / (len(common) + USER_SHRINK)
            other_cuisines = set(getattr(self.surveys.get(other), 'favorite_cuisines', []) or [])
            if own_cuisines and other_cuisines:
                similarity += 0.2 * len(own_cuisines & other_cuisines) / len(own_cuisines | other_cuisines)
            if similarity > 0:
                result[other] = similarity
        self._similar[user] = result
        return result

    def user_score(self, user, family, profile, mean):
        similar = self.similar_students(user, profile, mean)
        raters = self.ratings.by_family.get(family, {})
        if not raters:
            return None, 0
        # Older (and synthetic) ratings of this dish count less than recent real ones.
        newest = max(w for _, w in raters.values())
        nearby = sorted(((similar[v] * raters[v][1] / newest, v) for v in raters if v in similar), reverse=True)[:NEIGHBORS]
        total = sum(s for s, _ in nearby)
        if len(nearby) < 2 or total <= 1e-6:
            return None, 0
        deviation = sum(s * (raters[v][0] - self.ratings.user_mean[v]) for s, v in nearby) / total
        prediction = mean + deviation * total / (total + EVIDENCE_PRIOR)
        return clip(prediction), len(nearby)

    def predict(self, user, family, features, survey=None, implicit=None, names=None):
        """Predicted stars for `family`, the signals behind it, and a short human-readable reason."""
        explicit = self.ratings.by_user.get(user, {})
        if family in explicit:
            score = explicit[family][0]
            return score, {'own_rating': score}, f'You rated this {score:g}★'
        # Dishes the user put on a plate but never rated count as a soft "liked it".
        mean = self.ratings.user_mean.get(user, self.ratings.global_mean)
        profile = {**{f: (min(5.0, mean + 0.5), w) for f, w in (implicit or {}).items()}, **explicit}
        base, reasons = self.survey_score(family, features, survey)
        item, because = self.item_score(user, family, profile, mean) if profile else (None, None)
        peer, peers = self.user_score(user, family, profile, mean) if profile else (None, 0)
        collaborative = [value for value in (item, peer) if value is not None]
        weight = len(explicit) / (len(explicit) + BLEND_K) if collaborative else 0.0
        score = (1 - weight) * base + (weight * sum(collaborative) / len(collaborative) if collaborative else 0)
        if because and item >= base:
            reasons.insert(0, f'Because you liked {(names or {}).get(because, because)}')
        elif peer is not None and peer >= 3.75:
            reasons.insert(0, f'{peers} students with similar taste liked this')
        signals = {'survey': round(base, 2), 'similar_dishes': round(item, 2) if item is not None else None,
                   'similar_students': round(peer, 2) if peer is not None else None,
                   'collaborative_weight': round(weight, 2)}
        return clip(score), signals, reasons[0] if reasons else ''


def clip(value):
    return max(0.5, min(5.0, value))
