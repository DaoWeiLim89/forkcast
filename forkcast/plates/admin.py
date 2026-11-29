from django.contrib import admin

from .models import Plate, PlateItem, PlateSave


class PlateItemInline(admin.TabularInline):
    model = PlateItem
    raw_id_fields = ['dish']


@admin.register(Plate)
class PlateAdmin(admin.ModelAdmin):
    list_display = ['id', 'student', 'menu', 'rating', 'is_public', 'created_at']
    inlines = [PlateItemInline]
    raw_id_fields = ['menu']


admin.site.register(PlateSave)
