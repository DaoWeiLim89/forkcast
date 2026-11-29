"""Dish attributes read from menu data, shared by the recommender and the synthetic-data generator."""
import re

from dining.catalog import text

CUISINE_WORDS = {
    'Indian': ['curry', 'masala', 'dal', 'tikka', 'tandoori', 'naan', 'biryani', 'korma', 'samosa',
               'chana', 'paneer', 'vindaloo', 'saag', 'aloo'],
    'Italian': ['pasta', 'pizza', 'marinara', 'risotto', 'lasagna', 'alfredo', 'penne', 'ravioli',
                'parmesan', 'meatball', 'pesto', 'tortellini', 'calzone', 'fettuccine', 'spaghetti',
                'bruschetta', 'focaccia', 'ziti', 'italian', 'flatbread', 'gnocchi', 'carbonara'],
    'Mexican': ['taco', 'burrito', 'quesadilla', 'salsa', 'enchilada', 'fajita', 'tortilla', 'nacho',
                'tamale', 'carnitas', 'pico de gallo', 'queso', 'churro', 'chorizo', 'refried', 'elote',
                'tostada', 'al pastor', 'mexican', 'birria', 'barbacoa', 'cilantro lime'],
    'Chinese': ['stir fry', 'stir-fry', 'lo mein', 'kung pao', 'fried rice', 'orange chicken',
                'general tso', 'egg roll', 'dumpling', 'chow mein', 'sesame chicken', 'szechuan',
                'bok choy', 'wonton', 'potsticker', 'mapo', 'sweet and sour', 'mongolian', 'chinese'],
    'Mediterranean': ['hummus', 'falafel', 'tzatziki', 'gyro', 'pita', 'shawarma', 'tabbouleh', 'feta',
                      'kebab', 'couscous', 'baba ganoush', 'greek', 'dolma', 'mediterranean', 'athenian',
                      'jerusalem', 'za\'atar', 'harissa', 'souvlaki'],
    'American': ['burger', 'meatloaf', 'macaroni', 'mac and cheese', 'mac & cheese', 'hot dog',
                 'fried chicken', 'bbq', 'barbecue', 'mashed potatoes', 'pot roast', 'chicken tender',
                 'grilled cheese', 'french fries', 'wings', 'cornbread', 'biscuit', 'pancake', 'waffle',
                 'sloppy joe', 'pulled pork', 'tater tot', 'chicken patty', 'philly'],
}
SPICY_WORDS = ['spicy', 'buffalo', 'jalapeno', 'jalapeño', 'chipotle', 'sriracha', 'hot sauce', 'kung pao',
               'szechuan', 'cajun', 'gochujang', 'chili', 'chile', 'habanero', 'nashville hot',
               'firecracker', 'harissa', 'vindaloo', 'diablo', 'sambal', 'hot honey']

# Stations whose items are always-available basics or components (dressings, cereal, milk)
# rather than dishes a student would want recommended. Matched as whole words.
STAPLE_STATION_WORDS = ['salad bar', 'condiments', 'toppings', 'topping', 'cereal', 'coffee', 'tea',
                        'milk', 'fountain drinks', 'juice', 'spreads', 'dressing', 'breads', 'bagels',
                        'fruit', 'yogurt', 'drinks', 'batter', 'myo', 'omelette', 'deli meat',
                        'deli cheese', 'oatmeal', 'soft serve', 'gluten free', 'other food items',
                        'protein bar', 'pastries', 'deli', 'toasting', 'broth', 'omelets']


# Names ending in one of these are usually a component (a tortilla, a sauce), not a dish
# worth recommending on its own. They can still go on plates.
COMPONENT_LAST_WORDS = {'tortilla', 'tortillas', 'chips', 'chip', 'salsa', 'sauce', 'dressing', 'guacamole',
                        'cream', 'bun', 'buns', 'croutons', 'gravy', 'syrup', 'aioli', 'mayo', 'ketchup',
                        'mustard', 'relish', 'vinaigrette', 'glaze', 'seasoning', 'crust', 'butter', 'jam',
                        'jelly', 'hummus', 'pickles', 'onions', 'lettuce', 'tomato',
                        'tomatoes', 'olives', 'jalapenos', 'cilantro', 'lime', 'lemon', 'pepper', 'flakes',
                        'pcs', 'whites'}
COMPONENT_NAMES = {'salsa verde', 'pico de gallo', 'salsa roja', 'sour cream', 'shredded cheese'}


def is_component(name, calories=None):
    """Toppings, sauces, and other add-ons; anything under 20 calories a serving counts too."""
    words = text(name).split()
    return (not words or words[-1] in COMPONENT_LAST_WORDS or ' '.join(words) in COMPONENT_NAMES
            or (calories is not None and calories < 20))


def _pattern(words):
    # Whole words, allowing a plural ending ("tacos", "dumplings").
    return re.compile(r'(?<!\w)(?:' + '|'.join(re.escape(w) for w in words) + r')(?:e?s)?(?!\w)')


CUISINE_PATTERNS = {cuisine: _pattern(words) for cuisine, words in CUISINE_WORDS.items()}
SPICY_PATTERN = _pattern(SPICY_WORDS)


def is_staple_station(station):
    words = f' {text(station)} '
    return not station or any(f' {word} ' in words for word in STAPLE_STATION_WORDS)


def dish_features(dish):
    name = text(dish.name)
    labels = {label.casefold() for label in dish.diet_and_allergen_labels}
    calories = dish.calories or 0
    return {
        'cuisines': {c for c, pattern in CUISINE_PATTERNS.items() if pattern.search(name)},
        'spicy': bool(SPICY_PATTERN.search(name)),
        # Grams of protein / sugar per 100 calories: comparable across portion sizes.
        'protein_density': (dish.g_protein or 0) * 100 / calories if calories > 0 else None,
        'sugar_density': (dish.g_sugar or 0) * 100 / calories if calories > 0 else None,
        'vegetarian': 'vegetarian' in labels or 'vegan' in labels,
        'vegan': 'vegan' in labels,
        'labels': labels,
        'words': name,
    }


DIET_EXCLUDED_LABELS = {'gluten-free': {'wheat', 'gluten'}, 'dairy-free': {'dairy', 'milk'},
                        'nut-free': {'peanuts', 'tree nuts', 'nuts'}}


def blocked_by_survey(features, survey, ingredients=''):
    """Hard filters: allergies, diets, and disliked ingredients are never 'outweighed' by ratings."""
    if survey is None:
        return False
    labels = features['labels']
    if labels & {allergy.casefold() for allergy in survey.allergies}:
        return True
    restrictions = survey.dietary_restrictions
    if 'vegan' in restrictions and not features['vegan']:
        return True
    if 'vegetarian' in restrictions and not features['vegetarian']:
        return True
    if any(labels & DIET_EXCLUDED_LABELS.get(r, set()) for r in restrictions):
        return True
    words = features['words'] + ' ' + text(ingredients)
    return any(re.search(r'(?<!\w)' + re.escape(text(item)) + r'(?!\w)', words)
               for item in survey.disliked_ingredients if text(item))
