"""When can a plate (or a single dish) be eaten again?

Exact answer. A menu "can serve" a plate when it contains every dish family on the plate.
That is relational division: keep menus where the number of distinct plate families
found on the menu equals the number of families on the plate (GROUP BY … HAVING).

Forecast. Beyond the published menus we estimate from history. Dining halls rotate
menus on fixed cycles (most repeats in our archive are exactly 7 or 14 days apart), so we
look for the cycle length P that best explains the past: for each P from 1 to 28 days,
"of the past dates this was available, how often was it available again exactly P days
later?" The best P (smallest on ties) gives the next expected date, and that share is the
confidence. Each full cycle that passed on published menus without it halves the confidence.
"""
from collections import defaultdict
from datetime import timedelta

from django.db import connection

from dining.menu_dates import campus_today, published_menus

MAX_PERIOD = 28


def matching_menus(hall_pk, families, need, start=None, end=None):
    """Menus at one hall containing at least `need` of `families`, with how many they contain."""
    families = sorted(set(families))
    if not families:
        return []
    placeholders = ', '.join(['%s'] * len(families))
    sql = f"""
        SELECT m.id, m.date, m.meal, COUNT(DISTINCT d.name_key) AS matched
        FROM dining_menu m
        JOIN dining_menuitem mi ON mi.menu_id = m.id
        JOIN dining_dish d ON d.id = mi.dish_id
        WHERE m.dining_hall_id = %s
          AND d.name_key IN ({placeholders})
          {'AND m.date >= %s' if start else ''}
          {'AND m.date <= %s' if end else ''}
        GROUP BY m.id, m.date, m.meal
        HAVING COUNT(DISTINCT d.name_key) >= %s
        ORDER BY m.date, m.meal
    """
    params = [hall_pk, *families, *([start] if start else []), *([end] if end else []), need]
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        return [{'menu_id': row[0], 'date': _as_date(row[1]), 'meal': row[2], 'matched': row[3]}
                for row in cursor.fetchall()]


def _as_date(value):
    from datetime import date
    return value if isinstance(value, date) else date.fromisoformat(str(value))


def families_present(menu_ids, families):
    """{menu_id: set of the given families on that menu} (for listing what a near-miss lacks)."""
    from dining.models import MenuItem
    found = defaultdict(set)
    for menu_id, family in MenuItem.objects.filter(menu_id__in=menu_ids, dish__name_key__in=families).values_list(
            'menu_id', 'dish__name_key').distinct():
        found[menu_id].add(family)
    return found


def best_period(dates):
    """(period, share): the repeat cycle that best explains `dates` (sorted, distinct)."""
    present = set(dates)
    best = (None, 0.0)
    for period in range(1, MAX_PERIOD + 1):
        testable = [d for d in dates if d + timedelta(days=period) <= dates[-1]]
        if len(testable) < 2:
            break
        share = sum(d + timedelta(days=period) in present for d in testable) / len(testable)
        if share > best[1] + 1e-9:
            best = (period, share)
    return best


def forecast_next(dates, known_through):
    """Expected next date after `known_through` (the last date we have menus for)."""
    dates = sorted(set(dates))
    if len(dates) < 3:
        return {'status': 'not_enough_history', 'times_seen': len(dates),
                'last_seen': dates[-1] if dates else None}
    period, share = best_period(dates)
    if not period or share == 0:
        return {'status': 'no_pattern', 'times_seen': len(dates), 'last_seen': dates[-1]}
    step = timedelta(days=period)
    # Project every date from the most recent cycle forward (keeps multi-day runs intact).
    candidates = []
    for day in dates:
        if day > dates[-1] - step:
            while day <= known_through:
                day += step
            candidates.append(day)
    expected = min(candidates)
    missed = max(0, (known_through - dates[-1]).days // period)
    confidence = share * 0.5 ** missed
    return {'status': 'forecast', 'expected_date': expected, 'cycle_days': period,
            'cycle_share': round(share, 2), 'confidence': round(confidence, 2),
            'label': 'high' if confidence >= 0.6 else 'medium' if confidence >= 0.3 else 'low',
            'times_seen': len(dates), 'last_seen': dates[-1], 'missed_cycles': missed}


def published_through(hall_pk):
    menus = published_menus().filter(dining_hall_id=hall_pk).order_by('-date').values_list('date', flat=True)
    return menus.first()


def availability(hall_pk, families, names=None, today=None):
    """Everything the "When can I eat this again?" panel needs, for one hall."""
    families = sorted(set(families))
    names = names or {}
    today = today or campus_today()
    total = len(families)
    menus = matching_menus(hall_pk, families, max(1, total - 1))
    full = [m for m in menus if m['matched'] == total]
    upcoming = [m for m in full if m['date'] >= today]
    near = [m for m in menus if m['matched'] < total and m['date'] >= today][:5] if total >= 2 else []
    present = families_present([m['menu_id'] for m in near], families)
    for menu in near:
        menu['missing'] = [names.get(f, f) for f in families if f not in present[menu['menu_id']]]
    through = published_through(hall_pk) or today
    past_dates = [m['date'] for m in full]
    result = {'total': total, 'upcoming': upcoming[:8], 'near': near, 'published_through': through,
              'times_available': len({m['date'] for m in full if m['date'] < today}),
              'last_available': max((m['date'] for m in full if m['date'] < today), default=None)}
    result['forecast'] = None if upcoming else forecast_next(past_dates, max(through, today))
    return result
