import fcntl
import os
from datetime import date, timedelta
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from dining.menu_dates import campus_today
from dining.models import Dish, DiningHall, Menu, MenuItem, RefreshRun
from dining.nutrislice import collect_menus


@transaction.atomic
def apply_snapshots(foods, snapshots):
    """Only replace source menu appearances; never delete food versions or feedback."""
    Dish.objects.bulk_create([Dish(**values) for values in foods.values()],
                             batch_size=200, ignore_conflicts=True)
    dish_ids = dict(Dish.objects.filter(food_version_id__in=foods).values_list('food_version_id', 'pk'))
    halls = {}
    replaced, item_count = 0, 0
    for snapshot in snapshots:
        hall_id = snapshot['hall_id']
        if hall_id not in halls:
            halls[hall_id], _ = DiningHall.objects.get_or_create(hall_id=hall_id, defaults={'name': snapshot['hall']})
        lookup = {'dining_hall': halls[hall_id], 'date': snapshot['date'], 'meal_id': snapshot['meal_id']}
        if snapshot['items']:
            menu, _ = Menu.objects.get_or_create(**lookup, defaults={'meal': snapshot['meal']})
        else:
            menu = Menu.objects.filter(**lookup).first()
            if menu is None:
                continue  # Do not manufacture weeks of empty "available" future menus.
        menu.items.all().delete()
        items = []
        for entry in snapshot['items']:
            values = dict(entry)
            dish_id = dish_ids[values.pop('food_version_id')]
            items.append(MenuItem(menu=menu, dish_id=dish_id, **values))
        MenuItem.objects.bulk_create(items, batch_size=200)
        replaced += 1
        item_count += len(items)
    return replaced, item_count


class Command(BaseCommand):
    help = 'Refresh today and published future Nutrislice menus without reimporting historical CSVs.'

    def add_arguments(self, parser):
        parser.add_argument('--days-ahead', type=int, default=56, help='Lookahead window in days (0–90; default 56).')
        parser.add_argument('--start-date', type=date.fromisoformat, help='Optional explicit starting date for a controlled backfill.')
        parser.add_argument('--request-delay', type=float, default=1, help='Seconds between source requests (default 1).')
        parser.add_argument('--dry-run', action='store_true', help='Fetch/validate source data without changing the database.')
        parser.add_argument('--lock-file', type=Path, default=settings.BASE_DIR / '.menu-refresh.lock')

    def handle(self, *args, **options):
        today = campus_today()
        if not 0 <= options['days_ahead'] <= 90 or options['request_delay'] < 0:
            raise CommandError('Use --days-ahead 0–90 and a nonnegative --request-delay.')
        start = options['start_date'] or today
        end = today + timedelta(days=options['days_ahead'])
        if start > end or (today - start).days > 366:
            raise CommandError('Start date must be within the last year and not after the end of the lookahead window.')
        run = RefreshRun.objects.create(start_date=start, end_date=end)

        def finish(status, message='', menus=0, items=0):
            RefreshRun.objects.filter(pk=run.pk).update(status=status, message=message[:2000], menus=menus,
                                                         items=items, finished_at=timezone.now())

        descriptor = os.open(options['lock_file'], os.O_CREAT | os.O_RDWR, 0o600)
        with os.fdopen(descriptor, 'w') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                finish('skipped', 'Another menu refresh was running.')
                self.stdout.write('Another menu refresh is running; skipped.')
                return
            try:
                foods, snapshots = collect_menus(start, end, today=today,
                                                 request_delay=options['request_delay'], progress=self.stdout.write)
                if options['dry_run']:
                    count = sum(len(snapshot['items']) for snapshot in snapshots)
                    finish('dry-run', f'{len(foods)} food versions, {len(snapshots)} days', items=count)
                    self.stdout.write(f'Dry run: {len(foods)} food versions, {len(snapshots)} returned days, {count} menu items. Database unchanged.')
                    return
                menus, items = apply_snapshots(foods, snapshots)
            except Exception as error:
                finish('failed', str(error))
                raise CommandError(f'Menu refresh failed; existing menus were preserved: {error}') from error
            finish('ok', menus=menus, items=items)
            self.stdout.write(self.style.SUCCESS(f'Refreshed {menus} menus and {items} items for {start} through {end}.'))
