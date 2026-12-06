// Official Giphy JS SDKs, pointed at our own proxy instead of api.giphy.com so
// the real API key stays on the server. The SDK appends this placeholder key to
// each request; the Django proxy discards it and injects the configured key.
import {GiphyFetch, setServerUrl} from '@giphy/js-fetch-api';
import {href} from './base.js';

setServerUrl(href('/api/giphy/v1/'));
const client = new GiphyFetch('forkcast-proxy');

// renderGrid calls this with an offset and expects the raw GifsResult.
export function fetchGifPage(query, offset = 0) {
  const options = {limit: 24, offset, rating: 'pg-13'};
  return query ? client.search(query, options) : client.trending(options);
}

// The Grid renders the SDK's own GIF objects; the review stores a direct media URL.
export function gifMediaUrl(gif) {
  const images = gif.images || {};
  for (const name of ['downsized', 'fixed_height', 'original']) {
    const url = images[name]?.url;
    if (url) return url;
  }
  return '';
}
