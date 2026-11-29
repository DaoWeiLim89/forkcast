import csv
from pathlib import Path
from datetime import date
import json

from django.core.management.base import BaseCommand
from django.db import transaction

from dining.models import Dish, Menu, DiningHall, MenuItem, dish_name_key

foods_csv_path = (
    Path(__file__).resolve().parents[4]
    / "nutrislice-demo" / "output" / "history" / "foods.csv"
)

menus_occurrences_csv_path = (
    Path(__file__).resolve().parents[4]
    / "nutrislice-demo" / "output" / "history" / "menu_occurrences.csv"
)

def parse_number(value):
    return float(value) if value and value.strip() else None

def parse_boolean(value):
    value = (value or "").strip().lower()
    if not value:
        return None
    if value in ("true", "1"):
        return True
    if value in ("false", "0"):
        return False
    raise ValueError(f"Invalid boolean: {value!r}")

numeric_fields = [
    "serving_size_amount",
    "calories",
    "g_fat",
    "g_saturated_fat",
    "g_trans_fat",
    "mg_cholesterol",
    "g_carbs",
    "g_added_sugar",
    "g_sugar",
    "mg_potassium",
    "mg_sodium",
    "g_fiber",
    "g_protein",
    "mg_iron",
    "mg_calcium",
    "mg_vitamin_c",
    "iu_vitamin_a",
    "re_vitamin_a",
    "mcg_vitamin_a",
    "mg_vitamin_d",
    "mcg_vitamin_d",
]

csv.field_size_limit(10_000_000)

class Command(BaseCommand):
    help = "Import the archived Nutrislice dishes, halls, menus, and menu items"

    @transaction.atomic
    def handle(self, *args, **options):
        dishes = []
        with foods_csv_path.open(newline="", encoding="utf-8") as source:
            for row in csv.DictReader(source):
                values = {field: parse_number(row[field]) for field in numeric_fields}
                values.update({field: row[field] for field in (
                    "food_version_id", "food_id", "name", "description", "ingredients", "serving_size_unit"
                )})
                values.update(
                    name_key=dish_name_key(row["name"]),
                    diet_and_allergen_labels=[x.strip() for x in row["diet_and_allergen_labels"].split(";") if x.strip()],
                    has_nutrition_info=parse_boolean(row["has_nutrition_info"]),
                    source_food_json=json.loads(row["source_food_json"] or "{}"),
                )
                dishes.append(Dish(**values))
        fields = [f.name for f in Dish._meta.fields if f.name not in ("id", "food_version_id")]
        Dish.objects.bulk_create(dishes, batch_size=200, update_conflicts=True,
                                 update_fields=fields, unique_fields=["food_version_id"])
        dish_ids = dict(Dish.objects.values_list("food_version_id", "pk"))
        halls = {hall.hall_id: hall for hall in DiningHall.objects.all()}
        menus = {(str(m.date), m.dining_hall_id, m.meal_id): m for m in Menu.objects.all()}
        items = []
        with menus_occurrences_csv_path.open(newline="", encoding="utf-8") as source:
            for row in csv.DictReader(source):
                if row["hall_id"] not in halls:
                    halls[row["hall_id"]], _ = DiningHall.objects.get_or_create(
                        hall_id=row["hall_id"], defaults={"name": row["hall"]})
                hall = halls[row["hall_id"]]
                key = (row["date"], hall.pk, row["meal_id"])
                if key not in menus:
                    menus[key], _ = Menu.objects.get_or_create(
                        date=date.fromisoformat(row["date"]), dining_hall=hall,
                        meal_id=row["meal_id"], defaults={"meal": row["meal"]})
                values = {field: row[field] for field in (
                    "menu_item_id", "station_id", "station", "name", "source_last_updated", "source_url")}
                items.append(MenuItem(menu=menus[key], dish_id=dish_ids[row["food_version_id"]],
                                      source_item_json=json.loads(row["source_item_json"] or "{}"), **values))
        fields = [f.name for f in MenuItem._meta.fields if f.name not in ("id", "menu", "dish", "station_id")]
        MenuItem.objects.bulk_create(items, batch_size=300, update_conflicts=True,
                                     update_fields=fields, unique_fields=["menu", "dish", "station_id"])
        self.stdout.write(self.style.SUCCESS(
            f"Imported {Dish.objects.count()} dishes, {DiningHall.objects.count()} halls, "
            f"{Menu.objects.count()} menus, {MenuItem.objects.count()} menu items."))
