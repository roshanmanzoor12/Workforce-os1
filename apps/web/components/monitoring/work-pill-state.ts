// Presentation only: these values never grant or renew a work lease.
export const STATUS_FRESH_MS = 25000;
export const NOTICE_MS = 20000;
export type WorkState = "idle" | "confirming" | "checking" | "active" | "stopping" | "unknown" | "break";
export type Status = { state: string; work_control_eligible: boolean; device_online: boolean; work_authorized: boolean; signed_in_at?: string | null };
export function fresh(at: number, now: number) { return at > 0 && now >= at && now - at < STATUS_FRESH_MS; }
export function canStart(state: WorkState, status: Status | null, at: number, now: number, owner: boolean) {
  return owner && (state === "idle" || state === "break") && fresh(at, now) && status?.work_control_eligible === true && status.device_online === true && (status.state === "waiting_for_work_lease" || status.state === "work_authorized");
}
export function showControl(state: WorkState, status: Status | null) { return state !== "idle" || status?.work_control_eligible === true; }
export function appearance(state: WorkState, lastRenewed: number, now: number) {
  if (state === "active" && fresh(lastRenewed, now)) return { label: "Working", color: "#15803d", tone: "green" };
  if (state === "break") return { label: "On break", color: "#a16207", tone: "yellow" };
  if (state === "idle") return { label: "Not working", color: "#b91c1c", tone: "red" };
  return { label: state === "confirming" ? "Confirm work" : state === "stopping" ? "Stopping…" : "Check work status", color: "#475569", tone: "neutral" };
}
export function breakConfirmed(nativeEnded: boolean, serverEnded: boolean) { return nativeEnded && serverEnded; }
export function elapsed(start: number, now: number) {
  const seconds = start > 0 ? Math.max(0, Math.floor((now - start) / 1000)) : 0;
  return [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60].map(n => String(n).padStart(2, "0")).join(":");
}
