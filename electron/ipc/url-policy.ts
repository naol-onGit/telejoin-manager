/**
 * Pure URL policy helpers shared by window navigation guards and IPC sender
 * validation. Kept free of Electron imports so it can be unit tested in Node.
 */

/**
 * Compares a frame URL with the single renderer location the app allows.
 * - For the Vite dev server (http), any page on the same origin is allowed.
 * - For production (file://), only the exact index.html URL is allowed.
 * Credentials, query strings, and fragments never widen the match.
 */
export function isAllowedRendererUrl(url: string, allowedUrl: string): boolean {
  if (!url || !allowedUrl) {
    return false;
  }
  if (allowedUrl.startsWith("http://") || allowedUrl.startsWith("https://")) {
    try {
      return new URL(url).origin === new URL(allowedUrl).origin;
    } catch {
      return false;
    }
  }
  return url === allowedUrl;
}
