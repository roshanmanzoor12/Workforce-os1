"use client";
import { useEffect, useRef, useState } from "react";
import styles from "./attendance-ui.module.css";
import { estimateInterval, formatInterval } from "./attendance-view";
import { api } from "@/lib/api/client";
import { getAuthSession } from "@/lib/auth/session";
import { runtimeLogoutPending } from "@/lib/workspace/runtime-logout";
import type { AttendanceRecordPublic, AttendanceEventType } from "@/types/attendance";

type Snapshot = { employee_id: string; state: "not_working" | "working" | "break"; attendance: AttendanceRecordPublic | null;
  last_event_at: string | null; server_time: string; timezone: string; can_start: boolean; revision: string; attendance_date: string };
const labels: Record<AttendanceEventType, string> = { check_in: "Check in", check_out: "Check out", break_start: "Start break", break_end: "End break" };
export function SelfAttendance({workspaceId, userId, compact = false}: {workspaceId: string; userId: string; compact?: boolean}) {
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [history, setHistory] = useState<AttendanceRecordPublic[] | null>(null);
  const [received, setReceived] = useState(0);
  const [now, setNow] = useState(0);
  const [draft, setDraft] = useState("");
  const pending = useRef(false);
  const generation = useRef(0);
  const refreshVersion = useRef(0);
  const path = `/workspaces/${workspaceId}/attendance/self`;
  function requestOptions() {
    const auth = getAuthSession();
    if (runtimeLogoutPending() || auth?.user?.id !== userId || !auth.accessToken) throw new Error("Sign in again to view your attendance.");
    return {token: auth.accessToken, retryOnUnauthorized: false};
  }
  function stillOwnsView(g: number) {
    return g === generation.current && !runtimeLogoutPending() && getAuthSession()?.user?.id === userId;
  }
  async function refresh(g = generation.current) {
    const request = ++refreshVersion.current;
    try {
      const result = await api.get<Snapshot>(`${path}/status`, requestOptions());
      if (stillOwnsView(g) && request === refreshVersion.current) {const t = performance.now();setReceived(t);setNow(t);setSnapshot(result); setError("");}
    } catch (e) {if (stillOwnsView(g) && request === refreshVersion.current) {setSnapshot(null);setError(e instanceof Error ? e.message : "Attendance unavailable. Refresh or request review.");}}
  }
  useEffect(() => { const g = ++generation.current; setSnapshot(null);setError("");setNotice("");setDraft("");setHistory(null);
    pending.current = true;setBusy(true);
    void refresh(g).finally(() => {if (g === generation.current) {pending.current = false;setBusy(false);}}); return () => {generation.current++;};
    // The component is keyed by workspace ID by its parent.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [workspaceId, userId]);
  useEffect(() => {if (!notice) return;const t = window.setTimeout(() => setNotice(""), 20000);return () => window.clearTimeout(t);}, [notice]);
  // Local display clock only. No periodic API requests, telemetry or collector changes.
  useEffect(() => {const timer = window.setInterval(() => setNow(performance.now()), 1000);return () => window.clearInterval(timer);}, []);
  const elapsed = snapshot && snapshot.state !== "not_working" ? estimateInterval(snapshot.last_event_at, snapshot.server_time, received, now) : null;
  const stale = !!snapshot && now - received > 120000;
  async function action(event_type: AttendanceEventType) {
    if (pending.current || !snapshot || performance.now() - received > 120000 || !/^[0-9a-f]{64}$/.test(snapshot.revision)) return;
    if (!window.confirm(`${event_type === "check_out" && snapshot.state === "break" ? "End your break and check out" : labels[event_type]}? This saves your self-reported attendance only. It does not change monitoring permissions.`)) return;
    if (performance.now() - received > 120000) {setError("Attendance status needs refresh before confirming.");return;}
    pending.current = true;setBusy(true);setError("");const g = generation.current;
    try {
      await api.post(`${path}/events`, {event_type, expected_revision: snapshot.revision}, requestOptions());
      if (stillOwnsView(g)) {setNotice(`${labels[event_type]} recorded.`);setHistory(null);await refresh(g);}
    } catch (e) {if (g === generation.current) {setSnapshot(null);setError(e instanceof Error ? e.message : "Attendance action unavailable. Refresh before retrying.");}}
    finally {if (g === generation.current) {pending.current = false;setBusy(false);}}
  }
  async function loadHistory() {
    if (pending.current || !snapshot) return;
    const g = generation.current;pending.current = true;setBusy(true);
    try {
      const today = new Intl.DateTimeFormat("en-CA", {timeZone:snapshot.timezone,year:"numeric",month:"2-digit",day:"2-digit"}).formatToParts(new Date(snapshot.server_time));
      const part = (type: string) => today.find(p => p.type === type)?.value ?? "";
      const end = new Date(`${part("year")}-${part("month")}-${part("day")}T00:00:00Z`); const start = new Date(end.getTime() - 29 * 86400000);
      const result = await api.get<{attendance: AttendanceRecordPublic[]}>(`/workspaces/${workspaceId}/attendance/records`, {...requestOptions(),query:{employee_id:snapshot.employee_id,start_date:start.toISOString().slice(0,10),end_date:end.toISOString().slice(0,10)}});
      if (stillOwnsView(g)) setHistory(result.attendance ?? []);
    } catch (e) {if (g === generation.current) setError(e instanceof Error ? e.message : "Unable to load attendance history.");}
    finally {if (g === generation.current) {pending.current = false;setBusy(false);}}
  }
  const actions: AttendanceEventType[] = !snapshot ? [] : snapshot.state === "working" ? ["break_start", "check_out"] : snapshot.state === "break" ? ["break_end", "check_out"] : snapshot.can_start ? ["check_in"] : [];
  return <section aria-label="My attendance" className={`${styles.card} ${compact ? styles.compact : ""}`}>
    <h2 className={styles.title}>My attendance</h2>
    <small className={styles.muted}>Self-reported attendance</small>
    <small className={styles.notice}>Check-in and break records are saved independently of the monitoring Work Session. Before taking a break or checking out, end any active monitoring session using its visible End Work control. These attendance buttons do not stop or start monitoring.</small>
    {busy && !snapshot && <p role="status" className={styles.muted}>Loading attendance…</p>}
    {snapshot && <><span className={styles.status}><span aria-hidden="true" className={`${styles.dot} ${stale ? "" : styles[snapshot.state]}`} />{stale ? "Last confirmed: " : ""}{snapshot.state === "working" ? "Checked in" : snapshot.state === "break" ? "On break" : "Checked out"} · {snapshot.timezone}</span>
      <div className={styles.metrics}><div className={styles.metric}><small>Completed work · minutes</small><strong>{snapshot.attendance?.worked_minutes ?? 0}</strong></div><div className={styles.metric}><small>Completed breaks · minutes</small><strong>{snapshot.attendance?.break_minutes ?? 0}</strong></div></div>
      {elapsed !== null && <small>{snapshot.state === "break" ? "Current break" : "Current check-in interval"} · {formatInterval(elapsed)} (estimate from last saved event; not yet credited)</small>}
      {stale && <small role="status">Status is older than two minutes. Refresh attendance before making a change.</small>}
      {snapshot.last_event_at && <small>Last recorded event: {new Date(snapshot.last_event_at).toLocaleString()}</small>}</>}
    {error && <div role="alert" className={styles.error}><strong>Attendance unavailable</strong><div>{error}</div><small>No new attendance action has been confirmed. Refresh or ask your workspace administrator to review the error.</small></div>}{notice && <span role="status" className={styles.success}>{notice}</span>}
    <div className={styles.actions}>{actions.map(kind => <button key={kind} type="button" className={kind === "check_out" ? styles.danger : styles.primary} disabled={busy || stale} onClick={() => void action(kind)}>{labels[kind]}</button>)}
      <button type="button" disabled={busy} onClick={() => {if (pending.current) return;const g = generation.current;pending.current = true;setBusy(true);void refresh(g).finally(() => {if (g === generation.current) {pending.current = false;setBusy(false);}});}}>Refresh attendance</button></div>
    {!compact && <><button type="button" disabled={busy || !snapshot} onClick={() => void loadHistory()}>My last 30 days</button>
    {history && <div className={styles.tableWrap}>{history.length === 0 ? <small>No attendance records.</small> : <table><thead><tr><th>Date</th><th>Status</th><th>Work minutes</th><th>Break minutes</th></tr></thead><tbody>{history.map(row => <tr key={row.id}><td>{row.attendance_date}</td><td>{row.status}</td><td>{row.worked_minutes}</td><td>{row.break_minutes}</td></tr>)}</tbody></table>}</div>}
    <button type="button" onClick={() => setDraft(`Attendance review request\nDate: ${snapshot?.attendance_date ?? ""}\nWorkspace timezone: ${snapshot?.timezone ?? ""}\nPlease review my recorded attendance.\nRequested correction: \nReason: `)}>Prepare correction request</button>
    {draft && <div style={{display:"grid",gap:6}}><label htmlFor="attendance-review-draft">Correction request (copy and send to your authorized administrator; not submitted automatically)</label><textarea id="attendance-review-draft" rows={6} value={draft} onChange={e => setDraft(e.target.value)} /><button type="button" onClick={() => setDraft("")}>Close draft</button></div>}
    </>}
    {compact && <a href="/attendance">Open full attendance history</a>}
    <small className={styles.muted}>These records are not proof of device activity or a payroll approval. For missed or outdated events, request a human review.</small>
  </section>;
}
