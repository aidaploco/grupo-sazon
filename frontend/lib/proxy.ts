// The browser talks to this app; this app talks to the API. The address of the API is read per
// request from the environment, so one built image runs anywhere.

const ALLOWED_PREFIX = 'api'

/** The API URL for a proxied path, or null when the path is not a plain API path. */
export function buildTarget(base: string, segments: string[], search: string): URL | null {
  // A segment of "." or ".." (or an empty or slash-bearing one) could walk out of /api.
  if (segments.length === 0 || segments.some((s) => s === '' || s === '.' || s === '..' || /[/\\]/.test(s))) return null
  const url = new URL(`/${ALLOWED_PREFIX}/${segments.map(encodeURIComponent).join('/')}`, base)
  if (!url.pathname.startsWith(`/${ALLOWED_PREFIX}/`)) return null
  url.search = search
  return url
}
