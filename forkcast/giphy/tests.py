import io
import json
import urllib.parse
from unittest import mock

from django.core.cache import caches
from django.test import TestCase, override_settings

PAYLOAD = {
    "data": [{
        "id": "abc123",
        "title": "Surprised cat",
        "images": {
            "fixed_height_small": {"url": "https://media.giphy.com/media/abc123/200.gif"},
            "downsized": {"url": "https://media.giphy.com/media/abc123/giphy-downsized.gif"},
        },
    }],
    "pagination": {"total_count": 1},
}


def upstream_params(urlopen):
    return urllib.parse.parse_qs(urllib.parse.urlparse(urlopen.call_args[0][0].full_url).query)


class GiphyProxyTests(TestCase):
    def setUp(self):
        caches["giphy"].clear()

    def test_not_configured(self):
        with override_settings(GIPHY_API_KEY=""):
            response = self.client.get("/api/giphy/v1/gifs/search/", {"q": "cat"})
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["message"], "GIF search is not configured.")

    def test_rejects_unknown_endpoint(self):
        with override_settings(GIPHY_API_KEY="test-key"):
            self.assertEqual(self.client.get("/api/giphy/v1/gifs/random/").status_code, 404)

    @override_settings(GIPHY_API_KEY="test-key", GIPHY_RATING="pg-13")
    def test_returns_raw_giphy_json_and_injects_key(self):
        body = io.BytesIO(json.dumps(PAYLOAD).encode())
        with mock.patch("giphy.api.urllib.request.urlopen", return_value=body) as urlopen:
            response = self.client.get("/api/giphy/v1/gifs/search/", {
                "q": "cat", "offset": 24, "limit": 10, "api_key": "placeholder",
            })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), PAYLOAD)
        params = upstream_params(urlopen)
        self.assertEqual(params["api_key"], ["test-key"])
        self.assertEqual(params["q"], ["cat"])
        self.assertEqual(params["offset"], ["24"])
        self.assertEqual(params["limit"], ["10"])
        self.assertEqual(params["rating"], ["pg-13"])

    @override_settings(GIPHY_API_KEY="test-key", GIPHY_RATING="pg-13")
    def test_trending_needs_no_query(self):
        body = io.BytesIO(json.dumps(PAYLOAD).encode())
        with mock.patch("giphy.api.urllib.request.urlopen", return_value=body) as urlopen:
            response = self.client.get("/api/giphy/v1/gifs/trending")
        self.assertEqual(response.status_code, 200)
        self.assertIn("/trending?", urlopen.call_args[0][0].full_url)
        self.assertNotIn("q=", urlopen.call_args[0][0].full_url)

    @override_settings(GIPHY_API_KEY="test-key", GIPHY_HOURLY_BUDGET=1)
    def test_hourly_budget_returns_429(self):
        body = io.BytesIO(json.dumps(PAYLOAD).encode())
        with mock.patch("giphy.api.urllib.request.urlopen", return_value=body) as urlopen:
            first = self.client.get("/api/giphy/v1/gifs/search/", {"q": "cat"})
            second = self.client.get("/api/giphy/v1/gifs/search/", {"q": "dog"})
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 429)
        self.assertEqual(second.json()["message"], "GIF search has reached its hourly limit. Try again later.")
        self.assertEqual(urlopen.call_count, 1)

    @override_settings(GIPHY_API_KEY="test-key", GIPHY_HOURLY_BUDGET=1)
    def test_cached_query_does_not_spend_budget(self):
        body = io.BytesIO(json.dumps(PAYLOAD).encode())
        with mock.patch("giphy.api.urllib.request.urlopen", return_value=body) as urlopen:
            self.assertEqual(self.client.get("/api/giphy/v1/gifs/search/", {"q": "Cat"}).status_code, 200)
            self.assertEqual(self.client.get("/api/giphy/v1/gifs/search/", {"q": "cat"}).status_code, 200)
        self.assertEqual(urlopen.call_count, 1)
