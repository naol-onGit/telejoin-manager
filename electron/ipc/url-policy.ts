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

const NETWORK_PROTOCOLS = new Set(["http:", "https:", "ws:", "wss:"]);

/**
 * Decides whether a request made by the renderer session may leave the
 * machine. Non-network schemes (file, data, blob, devtools) are allowed.
 * In production the renderer has no network access at all; during Vite
 * development only the loopback dev server origin is allowed.
 */
export function isAllowedRendererRequestUrl(
  url: string,
  devRendererUrl: string | null
): boolean {
  if (!url) {
    return false;
  }
  let parsed: URL;
  try {
    parsed = new URL(url);
  } catch {
    return false;
  }
  if (!NETWORK_PROTOCOLS.has(parsed.protocol)) {
    return (
      parsed.protocol === "file:" ||
      parsed.protocol === "data:" ||
      parsed.protocol === "blob:" ||
      parsed.protocol === "devtools:"
    );
  }
  if (!devRendererUrl) {
    return false;
  }
  try {
    const dev = new URL(devRendererUrl);
    if (dev.protocol !== "http:" && dev.protocol !== "https:") {
      return false;
    }
    const expectedProtocols =
      dev.protocol === "https:" ? ["https:", "wss:"] : ["http:", "ws:"];
    return (
      expectedProtocols.includes(parsed.protocol) &&
      parsed.hostname === dev.hostname &&
      parsed.port === dev.port
    );
  } catch {
    return false;
  }
}
