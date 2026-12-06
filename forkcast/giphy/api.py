"""Giphy-compatible proxy for the official @giphy/js-fetch-api SDK.

The browser SDK is pointed at /api/giphy/v1/ with setServerUrl() and sends a
placeholder api_key. This view swaps in the server-side key, forwards only the
endpoints the review picker needs, and returns Giphy's JSON unchanged so the
SDK can parse it.

Giphy's quota is per API key and is measured in *requests per hour*, not GIFs
per response. Successful queries are cached for an hour and upstream calls are
counted against a per-hour budget so the shared key stays inside that quota.
"""

import json
import logging
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings
from django.core.cache import caches
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

logger = logging.getLogger(__name__)

cache = caches["giphy"]

UPSTREAM = "https://api.giphy.com/v1"
ALLOWED_ENDPOINTS = {"gifs/search", "gifs/trending", "stickers/search", "stickers/trending"}
ALLOWED_RATINGS = {"g", "pg", "pg-13", "r"}
DEFAULT_LIMIT = 24
MAX_LIMIT = 50
MAX_OFFSET = 4999
DEFAULT_CACHE_SECONDS = 3600
DEFAULT_HOURLY_BUDGET = 100


def _int(value, default, minimum, maximum):
    try:
        return max(minimum, min(int(value), maximum))
    except (TypeError, ValueError):
        return default


def _cache_seconds():
    return int(getattr(settings, "GIPHY_CACHE_SECONDS", DEFAULT_CACHE_SECONDS))


def _budget_key():
    # A new counter each clock hour; the old one expires on its own.
    return f"giphy:budget:{timezone.now():%Y%m%d%H}"


def _budget_spent():
    return int(cache.get(_budget_key(), 0) or 0)


def _spend_budget():
    key = _budget_key()
    cache.add(key, 0, DEFAULT_CACHE_SECONDS)
    try:
        cache.incr(key)
    except ValueError:
        cache.set(key, 1, DEFAULT_CACHE_SECONDS)


def _params(request):
    params = {
        "limit": _int(request.query_params.get("limit"), DEFAULT_LIMIT, 1, MAX_LIMIT),
        "offset": _int(request.query_params.get("offset"), 0, 0, MAX_OFFSET),
        "rating": getattr(settings, "GIPHY_RATING", "pg-13"),
    }
    if request.query_params.get("rating") in ALLOWED_RATINGS:
        params["rating"] = request.query_params["rating"]
    # Normalizing the query improves cache hits across users and devices.
    query = " ".join((request.query_params.get("q") or "").lower().split())[:100]
    if query:
        params["q"] = query
    language = (request.query_params.get("lang") or "").strip()[:16]
    if language:
        params["lang"] = language
    sort = (request.query_params.get("sort") or "").strip()
    if sort in {"relevant", "recent"}:
        params["sort"] = sort
    return params


@api_view(["GET"])
@permission_classes([AllowAny])
def proxy(request, endpoint):
    endpoint = endpoint.strip("/")
    if endpoint not in ALLOWED_ENDPOINTS:
        return Response({"message": "Unsupported GIF endpoint."}, status=404)
    api_key = getattr(settings, "GIPHY_API_KEY", "")
    if not api_key:
        return Response({"message": "GIF search is not configured."}, status=503)

    params = _params(request)
    cache_key = f"giphy:{endpoint}?{urllib.parse.urlencode(sorted(params.items()))}"
    payload = cache.get(cache_key)
    if payload is None:
        budget = int(getattr(settings, "GIPHY_HOURLY_BUDGET", DEFAULT_HOURLY_BUDGET))
        if _budget_spent() >= budget:
            return Response(
                {"message": "GIF search has reached its hourly limit. Try again later."},
                status=429,
            )
        url = f"{UPSTREAM}/{endpoint}?{urllib.parse.urlencode({**params, 'api_key': api_key})}"
        try:
            request_object = urllib.request.Request(url, headers={"User-Agent": "Forkcast/1.0"})
            with urllib.request.urlopen(request_object, timeout=8) as response:
                payload = json.load(response)
        except urllib.error.HTTPError as error:
            logger.warning("Giphy request failed with HTTP %s", error.code)
            message = ("Giphy's rate limit was reached. Try again later."
                       if error.code == 429 else "GIF search is unavailable right now.")
            return Response({"message": message}, status=429 if error.code == 429 else 502)
        except (urllib.error.URLError, TimeoutError, ValueError):
            logger.warning("Giphy request failed", exc_info=True)
            return Response({"message": "GIF search is unavailable right now."}, status=502)
        cache.set(cache_key, payload, _cache_seconds())
        _spend_budget()

    return Response(payload)
