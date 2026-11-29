const KEY = "jobextract.clientId";
const UUID4 = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

let cached: string | null = null;

/** Random ID that stands in for a login. Anyone holding it can read this browser's data. */
export function getClientId(): string {
  if (cached) return cached;
  let id: string | null = null;
  try {
    id = localStorage.getItem(KEY);
  } catch {
    // Storage blocked: fall through to an ID that lasts until reload.
  }
  if (!id || !UUID4.test(id)) {
    id = crypto.randomUUID();
    try {
      localStorage.setItem(KEY, id);
    } catch {
      // As above.
    }
  }
  cached = id;
  return id;
}
