// Display a review attachment inline when possible.
//
// Students paste either a direct image URL or a Giphy page link. Giphy page
// links point at an HTML page, so on their own the browser would only show the
// URL; rewrite them to the Giphy media CDN file first. Links we cannot turn
// into an image stay as a normal "View attachment" link.

const IMAGE_PATH = /\.(?:gif|png|jpe?g|webp|avif)$/i;
const GIPHY_ID = /^[A-Za-z0-9]{6,}$/;

const escapeHtml = value => String(value ?? '').replace(/[&<>"']/g, character => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[character]));

function httpUrl(value) {
  try {
    const url = new URL(value);
    return url.protocol === 'https:' || url.protocol === 'http:' ? url : null;
  } catch {
    return null;
  }
}

export function imageSource(value) {
  const url = httpUrl(value);
  if (!url) return null;
  const host = url.hostname.toLowerCase().replace(/^www\./, '');
  if (host === 'media.giphy.com' || host === 'i.giphy.com') return url.href;
  if (host === 'giphy.com') {
    const [section, ...rest] = url.pathname.split('/').filter(Boolean);
    if (!['gifs', 'stickers', 'embed'].includes(section) || !rest.length) return null;
    // /gifs/<slug>-<id> and /embed/<id> both end with the alphanumeric ID.
    const id = rest.join('/').split('-').pop();
    return GIPHY_ID.test(id) ? `https://media.giphy.com/media/${id}/giphy.gif` : null;
  }
  return IMAGE_PATH.test(url.pathname) ? url.href : null;
}

export function mediaMarkup(value, alt = 'Review attachment') {
  const url = httpUrl(value);
  if (!url) return '';
  const src = imageSource(value);
  if (!src) {
    return `<a class="review-media" href="${escapeHtml(url.href)}" target="_blank" rel="noopener noreferrer">View attachment</a>`;
  }
  return `<a class="review-media" href="${escapeHtml(url.href)}" target="_blank" rel="noopener noreferrer"><img src="${escapeHtml(src)}" alt="${escapeHtml(alt)}" loading="lazy" referrerpolicy="no-referrer"></a>`;
}
