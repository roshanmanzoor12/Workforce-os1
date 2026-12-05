"use client";

import { useEffect, useRef, useState } from "react";
import { WorkspaceRequired } from "@/components/workspace/workspace-required";
import { useWorkspace } from "@/contexts/workspace-context";
import { api } from "@/lib/api/client";
import NativeSessionFrameViewer from "@/components/monitoring/native-session-frame-viewer";

type DeviceCard = {
  employee_id: string; employee_name: string; device_id: string | null;
  device_name: string | null; device_status: string; last_seen_at: string | null;
  request_ready: boolean; session_id: string | null; session_status: string;
  expires_at: string | null; can_stop: boolean; can_view: boolean;
};
type Snapshot = { items: DeviceCard[]; has_more: boolean; offset: number };
const PAGE_SIZE = 8;
const states: Record<string, string> = {
  not_sharing: "Not sharing", requested: "Awaiting employee approval",
  accepted: "Approved; waiting for activation", active: "Approved session active",
  denied: "Declined", ended: "Sharing stopped", expired: "Expired",
  approval_unverified: "Native approval not verified", authorization_unavailable: "Work authorization unavailable",
};
const cardKey = (d: DeviceCard) => `${d.employee_id}:${d.device_id ?? "unpaired"}`;

export function NativeOwnerDashboard({ wall }: { wall: boolean }) {
  const { workspaceId, user } = useWorkspace();
  return <WorkspaceRequired>{workspaceId && user ?
    <Dashboard key={`${workspaceId}:${user.id}:${wall}`} workspaceId={workspaceId} wall={wall} /> : null}</WorkspaceRequired>;
}

function Dashboard({ workspaceId, wall }: { workspaceId: string; wall: boolean }) {
  const base = `/workspaces/${encodeURIComponent(workspaceId)}/live-monitoring`;
  const [search, setSearch] = useState("");
  const [targetDevice, setTargetDevice] = useState<string | null>(null);
  const [routeReady, setRouteReady] = useState(false);
  const [filter, setFilter] = useState("");
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState("");
  const [refresh, setRefresh] = useState(0);
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [loadedKey, setLoadedKey] = useState("");
  const [error, setError] = useState("");
  const [actionError, setActionError] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [paused, setPaused] = useState(false);
  const [visible, setVisible] = useState(true);
  const actionInFlight = useRef(false);
  const actionEpoch = useRef(0);
  const queryKey = `${filter}:${offset}:${targetDevice ?? "all"}`;
  const rows = loadedKey === queryKey && snapshot ? snapshot.items : [];
  const current = rows.find(x => cardKey(x) === selected) ?? rows[0];
  const rowCanShow = (row: DeviceCard) => row.can_view && row.session_status === "active" && Boolean(row.session_id && row.expires_at && Date.parse(row.expires_at) > Date.now());

  useEffect(() => {
    const device = !wall ? new URLSearchParams(window.location.search).get("device") : null;
    setTargetDevice(device && /^[0-9a-f-]{36}$/i.test(device) ? device : null);
    setRouteReady(true);
  }, [wall]);
  useEffect(() => {
    const visibility = () => setVisible(!document.hidden);
    visibility(); document.addEventListener("visibilitychange", visibility);
    return () => document.removeEventListener("visibilitychange", visibility);
  }, []);
  useEffect(() => {
    let dead = false, polling = false, lastSuccess = 0;
    let controller: AbortController | null = null;
    const poll = async () => {
      if (dead || !routeReady || polling || document.hidden || actionInFlight.current) return;
      polling = true;
      const epoch = actionEpoch.current;
      const request = new AbortController(); controller = request;
      const timer = window.setTimeout(() => request.abort(), 4500);
      try {
        const value = await api.request<Snapshot>(`${base}/native-dashboard`,
          { method: "GET", signal: request.signal, cache: "no-store" },
          { query: { search: filter, limit: PAGE_SIZE, offset, device_id: targetDevice } });
        if (dead || request.signal.aborted || epoch !== actionEpoch.current) return;
        if (!Array.isArray(value.items) || value.items.length > PAGE_SIZE) throw new Error("Invalid dashboard response");
        setSnapshot(value); setLoadedKey(queryKey); setError(""); lastSuccess = performance.now();
      } catch (cause) {
        if (!dead && epoch === actionEpoch.current) { setSnapshot(null); setError(cause instanceof Error ? cause.message : "Dashboard unavailable"); }
      } finally { window.clearTimeout(timer); polling = false; if (controller === request) controller = null; }
    };
    void poll();
    const interval = window.setInterval(() => void poll(), 2500);
    const watchdog = window.setInterval(() => {
      if (lastSuccess && performance.now() - lastSuccess > 7000) { setSnapshot(null); setError("Dashboard state stale; waiting for the server."); }
    }, 500);
    return () => { dead = true; controller?.abort(); window.clearInterval(interval); window.clearInterval(watchdog); };
  }, [base, filter, offset, queryKey, refresh, visible, routeReady, targetDevice]);

  const act = async (row: DeviceCard, stop: boolean) => {
    if (actionInFlight.current || !row.device_id || (stop ? !row.can_stop || !row.session_id : !row.request_ready)) return;
    if (!stop && !window.confirm(`Send one screen-sharing request to ${row.employee_name}? Capture requires fresh employee approval.`)) return;
    actionInFlight.current = true; actionEpoch.current += 1;
    setBusy(cardKey(row)); setActionError("");
    // Remove the viewer immediately while a Stop is in progress. Never present a stale success.
    if (stop) setSnapshot(previous => previous ? { ...previous, items: previous.items.map(x => cardKey(x) === cardKey(row) ? { ...x, can_view: false } : x) } : previous);
    const request = new AbortController();
    const timer = window.setTimeout(() => request.abort(), 10000);
    try {
      if (stop) await api.request(`${base}/native-dashboard/${encodeURIComponent(row.session_id!)}/stop`, { method: "POST", signal: request.signal });
      else await api.request(`${base}/live-sessions`, { method: "POST", signal: request.signal, body: JSON.stringify({ device_id: row.device_id, reason: "Manual screen-sharing request" }) });
    } catch (cause) {
      setActionError(cause instanceof Error ? cause.message : "Request outcome unavailable. Refresh before retrying.");
    } finally {
      window.clearTimeout(timer); actionInFlight.current = false;
      setBusy(null); setSnapshot(null); setRefresh(n => n + 1);
    }
  };
  const showCard = (row: DeviceCard, compact: boolean) => <article key={cardKey(row)} className="panel native-card" style={{ padding: 14, minWidth: 0 }}>
    <header style={{ display: "flex", justifyContent: "space-between", gap: 10, flexWrap: "wrap", marginBottom: 10 }}>
      <div><strong>{row.employee_name || "Employee"}</strong><div style={{ color: "#64748b", fontSize: 13 }}>{row.device_name ?? "No enrolled desktop"} · {row.device_status}</div></div>
      <strong style={{ fontSize: 13 }}>{states[row.session_status] ?? "Session unavailable"}</strong>
    </header>
    {rowCanShow(row) && visible && !paused && busy !== cardKey(row) ?
      <NativeSessionFrameViewer workspaceId={workspaceId} sessionId={row.session_id!} expiresAt={row.expires_at} compact={compact} /> :
      <div role="status" style={{ minHeight: compact ? 160 : 300, display: "grid", placeItems: "center", background: "#f1f3f5", color: "#475569", borderRadius: 6, padding: 20, textAlign: "center" }}>
        {paused ? "Viewer paused" : !visible ? "Tab hidden" : rowCanShow(row) ? "Viewer temporarily unavailable" : states[row.session_status] ?? "Not sharing"}
      </div>}
    <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center", marginTop: 12 }}>
      <button type="button" disabled={!row.request_ready || busy !== null} onClick={() => void act(row, false)}>Request sharing</button>
      <button type="button" disabled={!row.can_stop || busy !== null} onClick={() => void act(row, true)}>End request / sharing</button>
      {compact && rowCanShow(row) && <a href={`/monitoring/live-screen?device=${encodeURIComponent(row.device_id!)}`}>Open individual view</a>}
    </div>
    <p style={{ fontSize: 12, color: "#64748b", marginBottom: 0 }}>Last desktop heartbeat: {row.last_seen_at ? new Date(row.last_seen_at).toLocaleString() : "Not available"}. {row.request_ready ? "Eligible to request; employee approval is still required." : "A new request is unavailable or a session is already open."}</p>
  </article>;


  return <main style={{ padding: "clamp(16px,3vw,32px)", display: "grid", gap: 16 }}>
    <header><p style={{ color: "#64748b" }}>Workspace / Monitoring</p><h1>{wall ? "Live Screen Wall" : "Live Screen"}</h1><p>Only current, explicitly approved sessions requested by you can display native screen content. Requests are manual; viewing this page never starts capture.</p></header>
    <section className="panel" style={{ padding: 14, display: "flex", flexWrap: "wrap", gap: 10, alignItems: "center" }}>
      <form onSubmit={e => { e.preventDefault(); setOffset(0); setFilter(search.trim().slice(0,80)); setTargetDevice(null); setSelected(""); }}>
        <label>Employee or device <input value={search} maxLength={80} onChange={e => setSearch(e.target.value)} /></label> <button type="submit">Search</button>
      </form>
      {targetDevice && <button type="button" onClick={() => { setTargetDevice(null); setOffset(0); setSelected(""); }}>All devices</button>}
      <button type="button" onClick={() => setRefresh(n => n+1)}>Refresh</button>
      <button type="button" onClick={() => setPaused(p => !p)}>{paused ? "Resume viewer" : "Pause viewer"}</button>
      <button type="button" disabled={offset === 0 || busy !== null} onClick={() => { setOffset(n => Math.max(0,n-PAGE_SIZE)); setSelected(""); }}>Previous</button>
      <button type="button" disabled={loadedKey !== queryKey || !snapshot?.has_more || busy !== null} onClick={() => { setOffset(n => n+PAGE_SIZE); setSelected(""); }}>Next</button>
      <span>Page {Math.floor(offset/PAGE_SIZE)+1}</span>
    </section>
    {(error || actionError) && <p role="alert" style={{ padding: 12, color: "#9f1239", background: "#fff1f2" }}>{error || actionError}</p>}
    {!snapshot && !error && <p role="status">Loading authorized employee and session records…</p>}
    {snapshot && !rows.length && !error && <p>No authorized employees or devices on this page.</p>}
    {!wall && rows.length > 0 && <label>Select employee / device <select value={current ? cardKey(current) : ""} onChange={e => setSelected(e.target.value)}>{rows.map(row => <option key={cardKey(row)} value={cardKey(row)}>{row.employee_name} — {row.device_name ?? "Not enrolled"}</option>)}</select></label>}
    {wall ? <section style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(min(100%,320px),1fr))", gap: 12 }}>{rows.map(row => showCard(row,true))}</section> : current ? showCard(current,false) : null}
    <p style={{ color: "#64748b", fontSize: 12 }}>Pausing this viewer does not end the employee&apos;s approved sharing session. Use End request / sharing to stop your request.</p>
    <style jsx>{`button{border:1px solid #dbe1e9;border-radius:7px;background:#fff;padding:8px 11px;cursor:pointer}button:disabled{opacity:.5;cursor:not-allowed}input,select{border:1px solid #dbe1e9;border-radius:6px;padding:8px;max-width:100%;background:white;color:#17243b}`}</style>
  </main>;
}
