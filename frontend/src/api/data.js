import { authFetch, getCsrfToken } from '../features/auth/api.js';
import { href } from '../base.js';
export async function api(path, method = 'GET', body) {
  const options = {method, credentials:'include'};
  if (method !== 'GET') {
    options.headers = {'Content-Type':'application/json', 'X-CSRFToken':await getCsrfToken()};
    if (body !== undefined) options.body = JSON.stringify(body);
  }
  const response = await authFetch(href(`/api/${path}`), options);
  if (response.status === 204) return null;
  const data = response.headers.get('content-type')?.includes('application/json') ? await response.json() : {};
  if (!response.ok) {
    const error = new Error(data.detail || Object.entries(data).map(([key, values]) => `${key}: ${Array.isArray(values) ? values.join(' ') : JSON.stringify(values)}`).join('\n') || 'The request failed. Please try again.');
    error.status = response.status;
    throw error;
  }
  return data;
}

// Multipart version of api() for forms with files (plate photos). The browser sets the
// multipart boundary, so no Content-Type header is given here.
export async function apiForm(path, method, formData) {
  const response = await authFetch(href(`/api/${path}`), {
    method, credentials: 'include', headers: {'X-CSRFToken': await getCsrfToken()}, body: formData,
  });
  const data = response.headers.get('content-type')?.includes('application/json') ? await response.json() : {};
  if (!response.ok) {
    const error = new Error(data.detail || Object.entries(data).map(([key, values]) => `${key}: ${Array.isArray(values) ? values.join(' ') : JSON.stringify(values)}`).join('\n') || 'The request failed. Please try again.');
    error.status = response.status;
    throw error;
  }
  return data;
}
