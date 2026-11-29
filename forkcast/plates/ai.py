"""Optional AI plate-photo assist: which of this meal's dishes are in the photo, and how much?

The model only chooses among dish ids from the menu it is given, and the server discards
any id that is not on that menu. Nutrition is never taken from the model: it comes from
the Nutrislice data for the dishes the student confirms. The feature is off unless
ANTHROPIC_API_KEY is set (see settings).
"""
import base64
import json
from decimal import Decimal

from django.conf import settings

from .models import SERVINGS

DEFAULT_MODEL = 'claude-opus-5-5'

SCHEMA = {
    'type': 'object',
    'properties': {
        'items': {
            'type': 'array',
            'items': {
                'type': 'object',
                'properties': {
                    'dish_id': {'type': 'integer'},
                    'servings': {'type': 'number'},
                    'confidence': {'type': 'string', 'enum': ['high', 'medium', 'low']},
                },
                'required': ['dish_id', 'servings', 'confidence'],
                'additionalProperties': False,
            },
        },
        'note': {'type': 'string'},
    },
    'required': ['items', 'note'],
    'additionalProperties': False,
}

SYSTEM = (
    'You help college students log what they ate in a dining hall. You are given a photo of one '
    'plate and the list of dishes served at that meal, each with an id and its standard serving size. '
    'Identify which listed dishes are visible on the plate and estimate how many standard servings of '
    'each are present, in half-serving steps from 0.5 to 4. Only use ids from the list. If a food on '
    'the plate does not match any listed dish, leave it out and mention it briefly in the note. If the '
    'photo is not of food, return no items and say so in the note. Keep the note to one sentence.'
)


class PhotoAssistError(Exception):
    pass


def enabled():
    return bool(settings.ANTHROPIC_API_KEY)


def menu_lines(dishes):
    lines = []
    for dish in dishes:
        size = f'{dish.serving_size_amount:g} {dish.serving_size_unit}'.strip() if dish.serving_size_amount else 'unknown size'
        lines.append(f'{dish.pk}: {dish.name} (serving: {size}; station: {getattr(dish, "station", "")})')
    return '\n'.join(lines)


def nearest_serving(value):
    try:
        halves = round(float(value) * 2) / 2
    except (TypeError, ValueError):
        return Decimal('1')
    return min(SERVINGS, key=lambda s: abs(float(s) - halves))


def analyze(jpeg_bytes, dishes, client=None):
    """Return {'items': [{dish, servings, confidence}], 'note': str} for the given menu dishes."""
    if not enabled() and client is None:
        raise PhotoAssistError('Photo assist is not configured on this server.')
    import anthropic
    client = client or anthropic.Anthropic(api_key=settings.ANTHROPIC_API_KEY, timeout=60, max_retries=2)
    try:
        response = client.beta.messages.create(
            model=settings.PLATE_PHOTO_MODEL or DEFAULT_MODEL,
            max_tokens=4000,
            betas=['server-side-fallback-2026-07-01'],
            fallbacks='default',  # if the model declines, the API retries on a fallback model
            output_config={'effort': 'low', 'format': {'type': 'json_schema', 'schema': SCHEMA}},
            system=SYSTEM,
            messages=[{'role': 'user', 'content': [
                {'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/jpeg',
                                             'data': base64.standard_b64encode(jpeg_bytes).decode()}},
                {'type': 'text', 'text': 'Dishes served at this meal:\n' + menu_lines(dishes)},
            ]}],
        )
    except anthropic.RateLimitError:
        raise PhotoAssistError('Photo assist is busy right now. Pick your dishes by hand or try again shortly.')
    except (anthropic.APIConnectionError, anthropic.APITimeoutError):
        raise PhotoAssistError('Could not reach the photo assist service. Pick your dishes by hand.')
    except anthropic.APIStatusError as error:
        raise PhotoAssistError(f'Photo assist failed ({error.status_code}). Pick your dishes by hand.')
    if response.stop_reason == 'refusal':
        raise PhotoAssistError('Photo assist could not analyze this photo. Pick your dishes by hand.')
    text = next((block.text for block in response.content if block.type == 'text'), '')
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        raise PhotoAssistError('Photo assist returned an unreadable answer. Pick your dishes by hand.')
    allowed = {dish.pk for dish in dishes}
    items, seen = [], set()
    for entry in data.get('items', []):
        dish_id = entry.get('dish_id')
        if dish_id in allowed and dish_id not in seen:  # never trust ids that are not on this menu
            seen.add(dish_id)
            items.append({'dish': dish_id, 'servings': nearest_serving(entry.get('servings')),
                          'confidence': entry.get('confidence', 'low')})
    return {'items': items, 'note': str(data.get('note', ''))[:300]}
