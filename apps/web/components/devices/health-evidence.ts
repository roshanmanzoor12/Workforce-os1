// Presentation only; never infer collector state from historical evidence.
export const SNAPSHOT_MAX_AGE_MS = 60000;
export function snapshotFresh(generated: string, received: number, now: number): boolean {
  return Number.isFinite(Date.parse(generated)) && Number.isFinite(received) && Number.isFinite(now) && now >= received && now - received <= SNAPSHOT_MAX_AGE_MS;
}
export function stamp(value: string | null | undefined): string {
  if (!value || !Number.isFinite(Date.parse(value))) return "Unavailable";
  return new Date(value).toLocaleString();
}
export function deviceLabel(enabled: boolean, online: boolean, fresh: boolean): string {
  if (!fresh) return "Snapshot expired — refresh required";
  if (enabled === false) return "Disabled / revoked device";
  if (enabled !== true) return "Unknown device status";
  return online === true ? "Recent heartbeat at snapshot" : online === false ? "Offline or stale heartbeat at snapshot" : "Unknown connectivity";
}
export function receiptLabel(state: string | undefined, disclosed: boolean, fresh: boolean): string {
  if (!fresh) return "Snapshot expired — refresh required";
  if (disclosed !== true) return "Disclosure not granted — evidence hidden";
  switch(state) {
    case "never_received": return "No receipt recorded";
    case "recent_receipt": return "Recent historical receipt — not proof of active collection";
    case "older_receipt": return "Older historical receipt";
    case "disclosure_not_granted": return "Disclosure not granted — evidence hidden";
    default: return "Evidence unavailable";
  }
}
