from django.contrib import admin

from .models import Survey


@admin.register(Survey)
class SurveyAdmin(admin.ModelAdmin):
    list_display = ("student", "date_taken")
    search_fields = ("student__email", "student__username")
    list_filter = ("date_taken",)
