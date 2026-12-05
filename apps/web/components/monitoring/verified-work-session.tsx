"use client";

import { useEffect, useRef, useState } from "react";
import { usePathname } from "next/navigation";
import styles from "@/components/attendance/attendance-ui.module.css";
import { SelfAttendance } from "@/components/attendance/self-attendance";
import { appearance, breakConfirmed, canStart, elapsed, fresh, NOTICE_MS, showControl, type Status, type WorkState } from "./work-pill-state";
import { useWorkspace } from "@/contexts/workspace-context";
import { api } from "@/lib/api/client";
import { getAuthSession } from "@/lib/auth/session";
import { runtimeLogoutPending } from "@/lib/workspace/runtime-logout";

const bridge = "http://127.0.0.1:43891";
const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const capabilityPattern = /^[0-9A-F]{64}$/;
type Grant = { id: string; clientId: string; capability: string };
type State = WorkState;
// Deployment-level pilot option only; not a customer policy or authorization gate.
const breaksEnabled = process.env.NEXT_PUBLIC_WORK_SESSION_BREAKS !== "false";

async function local(path: string, body: object, timeout = 15000) {
  const health = await fetch(`${bridge}/health`, { cache: "no-store", signal: AbortSignal.timeout(3000) });
  const h = await health.json() as { ready?: boolean; nonce?: string };
  if (!health.ok || h.ready !== true || typeof h.nonce !== "string" || h.nonce.length < 32) throw new Error("Approved local Pairing Bridge unavailable.");
  const response = await fetch(`${bridge}/${path}`, { method: "POST", cache: "no-store", redirect: "error",
    headers: { "Content-Type": "application/json", "X-WorkforceOS-Nonce": h.nonce },
    body: JSON.stringify(body), signal: AbortSignal.timeout(timeout) });
  if (!response.ok) throw new Error("Local authorization unavailable or declined.");
  return await response.json() as { confirmed?: boolean; capability?: string; receipt?: string; ended?: boolean };
}

export function VerifiedWorkSession() {
  const { workspaceId, user, mode, navigationView, permissions, loading } = useWorkspace();
  if (loading || mode !== "workspace" || navigationView === "client" || !workspaceId || !user ||
      !permissions.some(p => ["monitoring.self.read", "monitoring.team.read", "monitoring.all.read"].includes(p))) return null;
  return <ScopedSession key={`${user.id}:${workspaceId}`} workspaceId={workspaceId} userId={user.id} canAccessAttendance={permissions.includes("attendance.self.read")} />;
}

function ScopedSession({ workspaceId, userId, canAccessAttendance }: { workspaceId: string; userId: string; canAccessAttendance: boolean }) {
  const pathname = usePathname();
  const [attendanceOpen, setAttendanceOpen] = useState(false);
  const [state, setState] = useState<State>("idle");
  const [message, setMessage] = useState("");
  const [code, setCode] = useState("");
  const [owner, setOwner] = useState(false);
  const [status, setStatus] = useState<Status | null>(null);
  const [statusAt, setStatusAt] = useState(0);
  const [now, setNow] = useState(0);
  const [lastRenewed, setLastRenewed] = useState(0);
  const [workSince, setWorkSince] = useState(0);
  const [breakSince, setBreakSince] = useState(0);
  const [notice, setNotice] = useState<{ text: string; at: number } | null>(null);
  const [details, setDetails] = useState(false);
  const stopBusy = useRef(false);
  const live = useRef<Grant | null>(null);
  const pending = useRef<string | null>(null);
  const generation = useRef(0);
  const busy = useRef(false);
  const mounted = useRef(false);
  const suspended = useRef(false);
  const ownsLock = useRef(false);
  const base = `/workspaces/${workspaceId}/agent-runtime`;
  const storageKey = `wfos-work-v4:${userId}:${workspaceId}`;
  const token = () => {
    const auth = getAuthSession();
    return auth?.user?.id === userId ? auth.accessToken : undefined;
  };
  function clearStored() { try { sessionStorage.removeItem(storageKey); } catch { /* expiry remains authoritative */ } }
  async function stopOne(id: string, grant?: Grant) {
    const t = token();
    if (grant) void local("end-work", { challenge_id: grant.id, capability: grant.capability }).catch(() => undefined);
    if (!t) return;
    try { await api.post(`${base}/stop`, { session_id: id }, { token: t, retryOnUnauthorized: false }); }
    catch { /* Existing server expiry is the fallback. */ }
  }

  useEffect(() => {
    let disposed = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const poll = async () => {
      const t = token();
      try {
        if (!t || runtimeLogoutPending()) throw new Error("Login unavailable");
        const result = await api.get<Status>(`${base}/my-status`, { token: t, retryOnUnauthorized: false });
        if (!disposed && token() && !runtimeLogoutPending()) {
          if (typeof result.work_control_eligible !== "boolean") throw new Error("Work status contract unavailable");
          setStatus(result); setStatusAt(Date.now());
        }
      } catch { if (!disposed) { setStatus(null); setStatusAt(0); } }
      finally { if (!disposed) timer = setTimeout(() => void poll(), 10000); }
    };
    void poll();
    return () => { disposed = true; if (timer) clearTimeout(timer); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => { setNow(Date.now()); const timer = window.setInterval(() => setNow(Date.now()), 1000); return () => window.clearInterval(timer); }, []);
  useEffect(() => {
    if (!notice) return;
    const timer = window.setTimeout(() => setNotice(null), NOTICE_MS);
    return () => window.clearTimeout(timer);
  }, [notice]);

  useEffect(() => {
    mounted.current = true; suspended.current = false;
    let disposed = false;
    let release: (() => void) | undefined;
    const hide = () => { suspended.current = true; };
    const show = () => { suspended.current = false; };
    window.addEventListener("pagehide", hide);
    window.addEventListener("pageshow", show);
    // Only one tab is the work-session owner. Cloned sessionStorage in a second
    // tab cannot silently acquire renewal while the first owner remains alive.
    if (!navigator.locks) setMessage("This browser does not support safe single-tab work authorization.");
    else void navigator.locks.request(storageKey, { ifAvailable: true }, async lock => {
      if (disposed) return;
      if (!lock) { setMessage("A different Workforce OS tab owns the work session. Use that tab or close it and reload this page."); return; }
      ownsLock.current = true; setOwner(true);
      try {
        const saved = sessionStorage.getItem(storageKey);
        if (saved && token() && !runtimeLogoutPending()) {
          const parsed = JSON.parse(saved) as Grant;
          if (uuid.test(parsed.id) && uuid.test(parsed.clientId) && capabilityPattern.test(parsed.capability)) {
            live.current = parsed; setState("checking"); setMessage("Checking the existing work authorization on this computer…");
          } else clearStored();
        } else clearStored();
      } catch { clearStored(); }
      await new Promise<void>(resolve => { release = resolve; });
    }).catch(() => { if (!disposed) setMessage("Unable to acquire work-session tab lock."); });
    return () => {
      disposed = true; mounted.current = false; generation.current++;
      window.removeEventListener("pagehide", hide); window.removeEventListener("pageshow", show);
      const grant = live.current; const id = grant?.id ?? pending.current;
      live.current = null; pending.current = null;
      if (ownsLock.current && !suspended.current) { clearStored(); if (id) void stopOne(id, grant ?? undefined); }
      ownsLock.current = false; release?.();
    };
    // This component is keyed by employee and workspace, so identity is fixed.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (state !== "active" && state !== "checking") return;
    let stopped = false; let running = false;
    const tick = async () => {
      const grant = live.current; const t = token();
      if (stopped || running || suspended.current || !grant || !ownsLock.current) return;
      running = true;
      try {
        if (!t || runtimeLogoutPending()) throw new Error("Login ended.");
        const proof = await local("renew-work", { challenge_id: grant.id, capability: grant.capability });
        if (typeof proof.receipt !== "string" || !/^\d{1,12}\.[0-9a-f]{64}$/.test(proof.receipt)) throw new Error("Local proof missing.");
        if (stopped || suspended.current || live.current !== grant || !token() || runtimeLogoutPending()) return;
        const result = await api.post<{ active: boolean; session_id: string }>(`${base}/heartbeat`, {
          session_id: grant.id, client_session_id: grant.clientId, native_receipt: proof.receipt,
        }, { token: t }); // Existing auth client can rotate the current login; server checks lineage.
        if (result.active !== true || result.session_id !== grant.id) throw new Error("Work authorization ended.");
        if (!stopped && live.current === grant) {
          const timestamp = Date.now();
          setNow(timestamp); setLastRenewed(timestamp); setWorkSince(previous => previous || timestamp);
          setState("active"); setMessage("Work authorized. Screen sharing requires separate approval.");
        }
      } catch {
        if (!stopped && live.current === grant) {
          live.current = null; clearStored(); setLastRenewed(0); setWorkSince(0); setState("unknown");
          setMessage("Renewal failed. Work authorization is no longer confirmed; retry End Work before starting again.");
          await stopOne(grant.id, grant);
        }
      } finally { running = false; }
    };
    void tick();
    const timer = window.setInterval(() => void tick(), 15000);
    const wake = () => void tick();
    window.addEventListener("pageshow", wake);
    return () => { stopped = true; window.clearInterval(timer); window.removeEventListener("pageshow", wake); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state]);

  async function start() {
    if (busy.current || stopBusy.current || !canStart(state, status, statusAt, Date.now(), owner) || !ownsLock.current || !token() || runtimeLogoutPending()) return;
    const resuming = state === "break";
    busy.current = true;
    const seq = ++generation.current;
    const valid = () => mounted.current && seq === generation.current && !!token() && !runtimeLogoutPending() && ownsLock.current && !suspended.current;
    let challenge: string | null = null; let grant: Grant | undefined;
    setState("confirming"); setMessage(""); setCode("");
    try {
      const clientId = crypto.randomUUID();
      const initialToken = token(); if (!initialToken) throw new Error("Sign in again.");
      const created = await api.post<{ challenge_id: string }>(`${base}/challenge`, { client_session_id: clientId }, { token: initialToken, retryOnUnauthorized: false });
      if (!uuid.test(created.challenge_id)) throw new Error("Invalid challenge response.");
      challenge = created.challenge_id;
      if (!valid()) return;
      pending.current = challenge; setCode(challenge.slice(0, 8).toUpperCase());
      const result = await local("confirm-work", { challenge_id: challenge }, 110000);
      if (result.confirmed !== true || typeof result.capability !== "string" || !capabilityPattern.test(result.capability)) throw new Error("Local confirmation declined, expired or unavailable.");
      grant = { id: challenge, clientId, capability: result.capability };
      if (!valid()) return;
      const currentToken = token(); if (!currentToken) return;
      const started = await api.post<{ session_id: string; active: boolean }>(`${base}/start`, { client_session_id: clientId, challenge_id: challenge }, { token: currentToken, retryOnUnauthorized: false });
      if (started.active !== true || started.session_id !== challenge) throw new Error("Work authorization not confirmed.");
      if (!valid()) return;
      sessionStorage.setItem(storageKey, JSON.stringify(grant));
      live.current = grant; pending.current = null; challenge = null;
      setWorkSince(0); setLastRenewed(0); setBreakSince(0);
      if (resuming) setNotice({ text: "Break ended. Checking work authorization…", at: Date.now() });
      setState("checking"); setMessage("Checking continuous local authorization…");
    } catch (err) {
      if (valid()) { setState(resuming ? "break" : "idle"); setMessage(err instanceof Error ? err.message : "Work confirmation failed."); setDetails(true); }
    } finally {
      if (challenge) { pending.current = null; await stopOne(challenge, grant); }
      if (mounted.current && seq === generation.current) setCode("");
      busy.current = false;
    }
  }

  async function end(asBreak = false) {
    const t = token();
    if (stopBusy.current || state === "stopping" || (asBreak && (!breaksEnabled || state !== "active" || !live.current))) return;
    if (state === "break") { setState("idle"); setBreakSince(0); setNotice(null); setMessage("Not working."); return; }
    stopBusy.current = true;
    generation.current++; const grant = live.current; live.current = null; pending.current = null; clearStored();
    setState("stopping"); setCode(""); setLastRenewed(0); setWorkSince(0);
    // Stop local renewal before waiting for either response. A break is only
    // displayed after both native and server stop confirmations, never on error.
    const localStop = grant ? local("end-work", { challenge_id: grant.id, capability: grant.capability }).then(r => r.ended === true).catch(() => false) : Promise.resolve(false);
    try {
      if (!t) throw new Error("Login unavailable");
      const result = await api.post<{ ended: boolean }>(`${base}/stop-workspace`, {}, { token: t, retryOnUnauthorized: false });
      if (result.ended !== true) throw new Error("Unconfirmed stop");
      const nativeEnded = await localStop;
      if ((asBreak || grant) && !breakConfirmed(nativeEnded, result.ended)) throw new Error("Local stop not fully confirmed");
      if (mounted.current) {
        const timestamp = Date.now();
        setNow(timestamp); setState(asBreak ? "break" : "idle"); setBreakSince(asBreak ? timestamp : 0);
        setMessage(asBreak ? "Work authorization ended. Resume requires a fresh confirmation." : "Not working.");
        setNotice(asBreak ? { text: "Break started at " + new Date(timestamp).toLocaleTimeString(), at: timestamp } : null);
      }
    } catch { if (mounted.current) { setState("unknown"); setMessage("Stop not fully confirmed. Retry End Work; no new heartbeat will be sent."); setDetails(true); } }
    finally { stopBusy.current = false; }
  }

  // Keep End Work accessible for a locally owned active/pending/uncertain session
  // even when an assignment disappears or the read-only status request fails.
  if (!showControl(state, status)) return null;
  const display = appearance(state, lastRenewed, now);
  const startAllowed = canStart(state, status, statusAt, now, owner);
  const unavailable = !fresh(statusAt, now) || !status ? "Work status is unavailable or stale. Refresh the page." : !status.work_control_eligible ? "An eligible assigned computer is required." : status.state === "device_offline" ? "Assigned computer is offline or its heartbeat is stale. Check Device Component Health." : !["waiting_for_work_lease", "work_authorized"].includes(status.state) ? "Work permission or enrollment needs review." : !status.device_online ? "Assigned computer is offline or its heartbeat is stale. Check Device Component Health." : !owner ? "Use the tab that owns the work session, or close other Workforce OS tabs and reload." : !startAllowed ? "Work permission or enrollment needs review." : "";
  const showMessage = details || state === "unknown" || state === "confirming" || state === "checking" || state === "stopping";
  return <section aria-label="Work session control" className={styles.dock}>
    {notice && now - notice.at < NOTICE_MS && <div role="status" style={{ marginBottom: 6, padding: 10, borderRadius: 10, background: "#fffbeb", border: "1px solid #fcd34d" }}>{notice.text}</div>}
    {showMessage && <div style={{ marginBottom: 6, padding: 10, background: "#fff", border: "1px solid #cbd5e1", borderRadius: 10 }}>
      {code && <div>Match the Windows prompt code: <strong>{code}</strong></div>}
      <div role="status">{message || "Start a disclosed work session on your assigned computer. Screen sharing requires separate approval."}</div>
      {state === "break" && <small>Local break timer only. Attendance records are not updated.</small>}
      {state === "idle" && !startAllowed && <small>Waiting for assigned device, permission or tab ownership.</small>}
    </div>}
    <div className={styles.dockMeta}>
    {(state === "idle" || state === "break") && !startAllowed && <div role="status">{unavailable}</div>}
    {status?.signed_in_at && fresh(statusAt, now) && Number.isFinite(Date.parse(status.signed_in_at)) && Date.parse(status.signed_in_at) <= now && <span>Signed in · {elapsed(Date.parse(status.signed_in_at), now)} (login age, not work time)</span>}
    <span>Session timer only · not attendance · <a href="/attendance">Attendance records</a></span>
    </div>
    {canAccessAttendance && status?.work_control_eligible === true && pathname !== "/attendance" && (state === "idle" || state === "break") && <div style={{marginTop:4}}>
      <button type="button" aria-expanded={attendanceOpen} onClick={() => setAttendanceOpen(v => !v)}>{attendanceOpen ? "Close attendance" : "My attendance"}</button>
      {attendanceOpen && <div className={styles.quick}><SelfAttendance workspaceId={workspaceId} userId={userId} compact /></div>}
    </div>}
    <div className={styles.pill}>
      <button type="button" aria-expanded={details} onClick={() => setDetails(v => !v)} >
        <span aria-hidden="true" style={{ width: 9, height: 9, borderRadius: "50%", background: display.color }} />
        {display.label}{display.tone === "green" && workSince > 0 ? ` · ${elapsed(workSince, now)}` : state === "break" ? ` · ${elapsed(breakSince, now)}` : ""}
      </button>
      {(state === "idle" || state === "break") && <button type="button" className={styles.primary} title={unavailable || "Start requires local confirmation"} disabled={!startAllowed} onClick={() => void start()}>{state === "break" ? "Resume" : "Start Work"}</button>}
      {state === "active" && breaksEnabled && fresh(lastRenewed, now) && <button type="button" onClick={() => void end(true)}>Break</button>}
      {state !== "idle" && <button type="button" className={styles.danger} disabled={state === "stopping"} onClick={() => void end()}>End Work</button>}
    </div>
  </section>;
}
