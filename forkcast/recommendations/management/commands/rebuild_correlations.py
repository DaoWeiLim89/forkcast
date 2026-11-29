from django.core.management.base import BaseCommand

from recommendations.services import rebuild_correlations


class Command(BaseCommand):
    help = 'Recompute every stored dish-pair statistic from the current reviews.'

    def handle(self, *args, **options):
        self.stdout.write(self.style.SUCCESS(f'Rebuilt {rebuild_correlations()} dish pairs.'))
