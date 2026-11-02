from django.contrib import admin
from .models import Review, DishSuggestion, SuggestionVote

admin.site.register([Review, DishSuggestion, SuggestionVote])
