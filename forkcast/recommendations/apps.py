from django.apps import AppConfig


class RecommendationsConfig(AppConfig):
    name = 'recommendations'

    def ready(self):
        from . import signals  # noqa: F401  (registers review signal handlers)
