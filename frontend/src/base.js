// The app can be served either from the site root (local development) or from
// a subpath (the deployed demo at /cse30246/forkcast/). Vite exposes the
// configured base through BASE_URL; BASE drops the trailing slash so it can be
// prefixed onto app-relative paths.
export const BASE = import.meta.env.BASE_URL.replace(/\/$/, "");

// Turn an app-relative path ("/menus", "/api/reviews/") into a URL the browser
// resolves inside the deployment subpath. External URLs pass through untouched.
export function href(path = "/") {
  if (/^[a-z][a-z\d+.-]*:/i.test(path) || path.startsWith("//")) return path;
  return `${BASE}${path.startsWith("/") ? path : `/${path}`}`;
}

// Strip the deployment subpath from a location pathname so the router can
// compare it with the app-relative routes declared in index.html.
export function route(pathname = location.pathname) {
  const path = BASE && pathname.startsWith(BASE)
    ? pathname.slice(BASE.length)
    : pathname;
  return path.replace(/\/$/, "") || "/";
}
