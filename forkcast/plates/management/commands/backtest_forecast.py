"""How accurate is the "next time it's served" forecast? Replay the menu archive.

For every dish family at each hall with at least 4 serving dates, and every point in its
history after the 3rd serving: pretend we only know menus up to that serving, forecast
the next date, and compare with the date it actually came back. Two simple baselines:
"same gap as last time" and "one week later".
"""
from collections import defaultdict
from datetime import timedelta

from django.core.management.base import BaseCommand

from dining.models import MenuItem
from plates.forecast import forecast_next
from recommendations.features import is_component, is_staple_station


class Command(BaseCommand):
    help = 'Replay menu history to measure the next-appearance forecast.'

    def add_arguments(self, parser):
        parser.add_argument('--all-stations', action='store_true', help='Include staples (salad bar, cereal…).')

    def handle(self, *args, **options):
        dates = defaultdict(set)
        for family, name, station, hall, day in MenuItem.objects.values_list(
                'dish__name_key', 'dish__name', 'station', 'menu__dining_hall_id', 'menu__date'):
            if options['all_stations'] or not (is_staple_station(station) or is_component(name)):
                dates[(hall, family)].add(day)
        errors = defaultdict(list)
        by_label = defaultdict(list)
        rotating = defaultdict(list)
        for days in dates.values():
            days = sorted(days)
            if len(days) < 4:
                continue
            for i in range(3, len(days)):
                history, actual = days[:i], days[i]
                result = forecast_next(history, history[-1])
                if result['status'] != 'forecast':
                    continue
                error = (result['expected_date'] - actual).days
                errors['forecast (best cycle)'].append(error)
                errors['same gap as last time'].append((history[-1] + (history[-1] - history[-2]) - actual).days)
                errors['one week later'].append((history[-1] + timedelta(days=7) - actual).days)
                by_label[result['label']].append(error)
                if result['cycle_days'] > 1:
                    rotating['forecast (best cycle)'].append(error)
                    rotating['same gap as last time'].append((history[-1] + (history[-1] - history[-2]) - actual).days)
                    rotating['one week later'].append((history[-1] + timedelta(days=7) - actual).days)

        def report(title, groups):
            self.stdout.write(title)
            for name, values in groups.items():
                n = len(values)
                exact = sum(e == 0 for e in values) / n
                within = sum(abs(e) <= 1 for e in values) / n
                within3 = sum(abs(e) <= 3 for e in values) / n
                self.stdout.write(f'  {name:24s} n={n:6d}  exact {exact:6.1%}  ±1 day {within:6.1%}  ±3 days {within3:6.1%}')

        if not errors:
            self.stdout.write('Not enough menu history to backtest.')
            return
        report('All forecasts:', errors)
        report('\nDishes on a multi-day cycle (not served daily):', rotating)
        report('\nBy the confidence label shown to students:', dict(sorted(by_label.items())))
