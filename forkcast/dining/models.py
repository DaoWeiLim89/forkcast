from django.db import models


def dish_name_key(name):
    """Normalized dish name: identifies the same recipe across source versions and dates.

    Nutrislice sometimes issues a new food ID for a recurring dish, so plates and
    recommendations match on this key (plus the menu's hall where that matters).
    """
    return ' '.join((name or '').split()).casefold()


class Dish(models.Model):
    food_version_id = models.CharField(max_length=255, unique=True)
    food_id = models.CharField(max_length=255, db_index=True)

    name = models.CharField(max_length=255)
    name_key = models.CharField(max_length=255, db_index=True, blank=True)
    description = models.TextField(blank=True)
    ingredients = models.TextField(blank=True)

    serving_size_amount = models.FloatField(null=True, blank=True)
    serving_size_unit = models.CharField(max_length=100, blank=True)

    calories = models.FloatField(null=True, blank=True)

    g_fat = models.FloatField(null=True, blank=True)
    g_saturated_fat = models.FloatField(null=True, blank=True)
    g_trans_fat = models.FloatField(null=True, blank=True)
    g_carbs = models.FloatField(null=True, blank=True)
    g_added_sugar = models.FloatField(null=True, blank=True)
    g_sugar = models.FloatField(null=True, blank=True)
    g_fiber = models.FloatField(null=True, blank=True)
    g_protein = models.FloatField(null=True, blank=True)

    mg_cholesterol = models.FloatField(null=True, blank=True)
    mg_potassium = models.FloatField(null=True, blank=True)
    mg_sodium = models.FloatField(null=True, blank=True)
    mg_iron = models.FloatField(null=True, blank=True)
    mg_calcium = models.FloatField(null=True, blank=True)
    mg_vitamin_c = models.FloatField(null=True, blank=True)

    iu_vitamin_a = models.FloatField(null=True, blank=True)
    re_vitamin_a = models.FloatField(null=True, blank=True)
    mcg_vitamin_a = models.FloatField(null=True, blank=True)
    mg_vitamin_d = models.FloatField(null=True, blank=True)
    mcg_vitamin_d = models.FloatField(null=True, blank=True)

    diet_and_allergen_labels = models.JSONField(default=list, blank=True)
    has_nutrition_info = models.BooleanField(null=True, blank=True)
    source_food_json = models.JSONField(default=dict, blank=True)

    def save(self, *args, **kwargs):
        self.name_key = dish_name_key(self.name)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class DiningHall(models.Model):
    hall_id = models.CharField(max_length=255, unique=True)
    name = models.CharField(max_length=255)

    def __str__(self):
        return self.name
class Menu(models.Model):
    date = models.DateField()
    dining_hall = models.ForeignKey(DiningHall, on_delete=models.CASCADE, related_name="menus")
    meal_id = models.CharField(max_length=255)
    meal = models.CharField(max_length=255)

    dishes = models.ManyToManyField(Dish, through="MenuItem", related_name="menus")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["date", "dining_hall", "meal_id"],
                name="unique_hall_date_meal",
            )
        ]

    def __str__(self):
        return f"{self.dining_hall.name} - {self.date} - {self.meal}"

class MenuItem(models.Model):
    menu = models.ForeignKey(Menu, on_delete=models.CASCADE, related_name="items")
    dish = models.ForeignKey("Dish", on_delete=models.PROTECT, related_name="menu_items")
    
    menu_item_id = models.CharField(max_length=255)
    station_id = models.CharField(max_length=255, blank=True)
    station = models.CharField(max_length=255, blank=True)
    name = models.CharField(max_length=255, blank=True)

    source_last_updated = models.CharField(max_length=255, blank=True)
    source_url = models.URLField(max_length=2000, blank=True)
    source_item_json = models.JSONField(default=dict, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["menu", "dish", "station_id"],
                name="unique_menu_item_station",
            )
        ]

    def __str__(self):
        return f"{self.name} ({self.station})"

class RefreshRun(models.Model):
    """One run of `manage.py refresh_menus`, so the deployed site can show whether the timer works."""

    started_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=20, default='running')  # running, ok, failed, skipped, dry-run
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    menus = models.IntegerField(default=0)
    items = models.IntegerField(default=0)
    message = models.TextField(blank=True)

    class Meta:
        indexes = [models.Index(fields=['status', '-finished_at'], name='refresh_status_recent_idx')]

    def __str__(self):
        return f'{self.started_at:%Y-%m-%d %H:%M} {self.status}'
