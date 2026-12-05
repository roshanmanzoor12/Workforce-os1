// Browser preferences are hints only. Membership must always be verified by the API.
const PREFIX = "workforce:v2:workspace:";
type Preference = "id" | "mode";
function key(userId: string | null | undefined, field: Preference): string | null {
  return userId ? `${PREFIX}${encodeURIComponent(userId)}:${field}` : null;
}
export function readUserWorkspacePreference(userId: string | null | undefined, field: Preference): string | null {
  const storageKey = key(userId, field);
  if (!storageKey || typeof window === "undefined") return null;
  try { return window.localStorage.getItem(storageKey); } catch { return null; }
}
export function writeUserWorkspacePreference(userId: string | null | undefined, field: Preference, value: string | null): void {
  const storageKey = key(userId, field);
  if (!storageKey || typeof window === "undefined") return;
  try {
    if (value === null) window.localStorage.removeItem(storageKey);
    else window.localStorage.setItem(storageKey, value);
  } catch { /* Storage may be disabled; live selection still works. */ }
}
