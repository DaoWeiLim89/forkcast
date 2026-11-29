"""Validate, orient, resize, and thumbnail uploaded plate photos (binaries stay out of the database)."""
import uuid
from io import BytesIO

from django.core.files.base import ContentFile
from PIL import Image, ImageOps, UnidentifiedImageError
from rest_framework.exceptions import ValidationError

MAX_BYTES = 5 * 1024 * 1024
MAX_PIXELS = 40_000_000
ALLOWED_FORMATS = {'JPEG', 'PNG', 'WEBP'}
FULL_SIZE = 1280
THUMB_SIZE = 400


def _jpeg(image, size):
    copy = image.copy()
    copy.thumbnail((size, size))
    buffer = BytesIO()
    copy.save(buffer, format='JPEG', quality=85, optimize=True)
    return buffer.getvalue()


def process_photo(upload):
    """Return (full ContentFile, thumbnail ContentFile, full JPEG bytes) or raise ValidationError."""
    if upload.size > MAX_BYTES:
        raise ValidationError({'photo': 'Use a photo under 5 MB.'})
    try:
        image = Image.open(upload)
        if image.format not in ALLOWED_FORMATS:
            raise ValidationError({'photo': 'Use a JPEG, PNG, or WebP photo.'})
        if image.width * image.height > MAX_PIXELS:
            raise ValidationError({'photo': 'That photo has too many pixels.'})
        image.verify()          # detects truncated/corrupt files
        upload.seek(0)
        image = Image.open(upload)
        image = ImageOps.exif_transpose(image).convert('RGB')  # phone photos store rotation separately
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise ValidationError({'photo': 'That file is not a readable image.'})
    name = uuid.uuid4().hex
    full = _jpeg(image, FULL_SIZE)
    return ContentFile(full, name=f'{name}.jpg'), ContentFile(_jpeg(image, THUMB_SIZE), name=f'{name}.jpg'), full
