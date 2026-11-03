from zoneinfo import ZoneInfo

from django.db.models import Max, Min
from django.utils import timezone

from .models import Menu


CAMPUS_ZONE = ZoneInfo('America/Indiana/Indianapolis')


def campus_today():
    return timezone.localdate(timezone=CAMPUS_ZONE)


def published_menus():
    return Menu.objects.filter(items__isnull=False)


def default_menu_date(today=None):
    today = today or campus_today()
    menus = published_menus()
    if menus.filter(date=today).exists():
        return today
    # Preserve archive browsing before the first live refresh, without defaulting
    # to the farthest future date once lookahead menus have been collected.
    return (menus.filter(date__lt=today).aggregate(value=Max('date'))['value']
            or menus.filter(date__gt=today).aggregate(value=Min('date'))['value'])
