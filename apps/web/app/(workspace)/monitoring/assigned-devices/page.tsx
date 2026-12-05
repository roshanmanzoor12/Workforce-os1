"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { Activity, AppWindow, Camera, ChevronRight, Monitor, RefreshCw, Search, ShieldCheck, Wifi, WifiOff } from "lucide-react";
import { useWorkspace } from "@/contexts/workspace-context";
import { api } from "@/lib/api/client";

type ActivitySignal = { state: string; observed_at: string };
type AssignedDevice = {
  device_id: string; device_uuid: string; hostname: string; os: string;
  agent_version: string | null; status: string; online: boolean; last_seen_at: string | null;
  employee_id: string | null; employee_user_id: string | null; employee_name: string | null;
  occupation: string | null; last_activity: ActivitySignal | null;
  activity_events_24h: number; app_intervals_24h: number; app_seconds_24h: number;
  website_intervals_24h: number; website_seconds_24h: number;
  employee_screenshots_completed_24h: number | null; employee_live_session_status: string | null; screenshot_permission: boolean; live_screen_permission: boolean;
};
type Result = {
  generated_at: string; window_hours: number;
  summary: { registered: number; assigned: number; online: number;
    reporting_activity: number; reporting_apps: number; reporting_websites: number };
  devices: AssignedDevice[];
};
const panel: React.CSSProperties = { background: "#fffdfa", border: "1px solid #e7e0d7", borderRadius: 14 };
const formatDate = (s: string | null) => s ? new Date(s).toLocaleString() : "Never";
const asMinutes = (seconds: number) => `${Math.round(seconds / 60).toLocaleString()} min`;

export default function AssignedDevicesMonitoringPage() {
  const { workspaceId } = useWorkspace();
  const [data, setData] = useState<Result | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const load = useCallback(async () => {
    if (!workspaceId) return;
    setLoading(true); setError("");
    try {
      const next = await api.get<Result>(`/workspaces/${workspaceId}/monitoring/assigned-devices`);
      setData(next);
    } catch (e) { setError(e instanceof Error ? e.message : "Unable to load live device monitoring."); }
    finally { setLoading(false); }
  }, [workspaceId]);
  useEffect(() => {
    void load();
    const timer = setInterval(() => void load(), 30_000);
    return () => clearInterval(timer);
  }, [load]);
  const devices = useMemo(() => (data?.devices ?? []).filter(d =>
    [d.hostname, d.employee_name ?? "", d.occupation ?? ""].join(" ").toLowerCase()
      .includes(query.toLowerCase().trim())), [data, query]);
  const selected = devices.find(d => d.device_id === selectedId) ?? devices[0] ?? null;
  const cards = [
    { label: "Registered computers", value: data?.summary.registered ?? "—" },
    { label: "Assigned employees' devices", value: data?.summary.assigned ?? "—" },
    { label: "Online now", value: data?.summary.online ?? "—" },
    { label: "Reporting activity (24h)", value: data?.summary.reporting_activity ?? "—" },
  ];
  return <main style={{ padding: "clamp(16px,3vw,32px)", minHeight: "100%", color: "#14233b", background: "#faf9f6" }}>
    <div style={{ display: "flex", alignItems: "flex-end", justifyContent: "space-between", flexWrap: "wrap", gap: 16, marginBottom: 22 }}>
      <div>
        <p style={{ color: "#69768b", fontSize: 12, marginBottom: 6 }}>Workspace / Monitoring / Assigned devices</p>
        <h1 style={{ margin: 0, fontSize: 29, fontWeight: 750 }}>Employee device monitoring</h1>
        <p style={{ color: "#64748b", marginTop: 7, fontSize: 14 }}>Real Windows Agent signals, linked to the employee account. Refreshes every 30 seconds.</p>
      </div>
      <div style={{ display: "flex", gap: 9 }}>
        <Link href="/devices/setup" style={{ padding: "10px 13px", borderRadius: 9, background: "#192536", color: "white", fontSize: 13 }}>Assign a computer</Link>
        <button type="button" onClick={() => void load()} disabled={loading} style={{ padding: "10px 13px", borderRadius: 9, border: "1px solid #d8dce1", background: "white", cursor: "pointer", display: "flex", alignItems: "center", gap: 6 }}><RefreshCw size={15} /> Refresh</button>
      </div>
    </div>
    {error && <p role="alert" style={{ padding: 14, color: "#991b1b", background: "#fef2f2", borderRadius: 9 }}>{error}. The backend may need the new endpoint or you may lack owner monitoring permission.</p>}
    <section style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(170px,1fr))", gap: 12, marginBottom: 15 }}>
      {cards.map(c => <div key={c.label} style={{ ...panel, padding: 18 }}><div style={{ color: "#6b7890", fontSize: 12 }}>{c.label}</div><div style={{ fontSize: 27, fontWeight: 750, marginTop: 6 }}>{c.value}</div></div>)}
    </section>
    <div style={{ display: "grid", gridTemplateColumns: "minmax(270px,1fr) minmax(300px,1.45fr)", gap: 14, alignItems: "start" }}>
      <section style={{ ...panel, padding: 16 }}>
        <div style={{ display: "flex", gap: 8, alignItems: "center", marginBottom: 12 }}><Search size={16} color="#7a8795" /><input value={query} onChange={e => setQuery(e.target.value)} placeholder="Search by employee, PC or occupation" aria-label="Search assigned devices" style={{ border: 0, background: "transparent", outline: 0, width: "100%", fontSize: 13 }} /></div>
        {devices.length === 0 ? <p style={{ color: "#64748b", fontSize: 13 }}>No registered computers match. An invitation is not an installed device.</p> : devices.map(d => <button key={d.device_id} type="button" onClick={() => setSelectedId(d.device_id)} style={{ width: "100%", textAlign: "left", background: selected?.device_id === d.device_id ? "#fff3d5" : "#fff", border: "1px solid #ece5d8", borderRadius: 10, padding: 12, marginTop: 8, cursor: "pointer" }}>
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}><Monitor size={19} /><div style={{ flex: 1 }}><strong style={{ fontSize: 14 }}>{d.employee_name ?? "Unassigned employee"}</strong><div style={{ color: "#64748b", fontSize: 12 }}>{d.hostname} · {d.occupation ?? "No occupation"}</div></div>{d.online ? <Wifi size={17} color="#16814a" /> : <WifiOff size={17} color="#a05d12" />}<ChevronRight size={16} color="#7c8797" /></div>
        </button>)}
      </section>
      <section style={{ ...panel, padding: 18 }}>
        {!selected ? <p style={{ color: "#64748b", fontSize: 14 }}>Select a real registered computer to see authorized reporting.</p> : <>
          <div style={{ display: "flex", justifyContent: "space-between", gap: 16 }}><div><h2 style={{ margin: "0 0 3px", fontSize: 21 }}>{selected.employee_name ?? "Unassigned device"}</h2><div style={{ color: "#64748b", fontSize: 13 }}>{selected.hostname} · {selected.os} · {selected.occupation ?? "No occupation"}</div></div><span style={{ alignSelf: "flex-start", padding: "5px 10px", fontSize: 12, borderRadius: 16, background: selected.online ? "#ddf6e9" : "#fff0d9", color: selected.online ? "#166534" : "#92400e" }}>{selected.online ? "Online" : "Offline / no recent heartbeat"}</span></div>
          <p style={{ color: "#64748b", fontSize: 12 }}>Last heartbeat: {formatDate(selected.last_seen_at)} · Agent {selected.agent_version ?? "Unknown"}</p>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(2,minmax(0,1fr))", gap: 10, margin: "18px 0" }}>
            {[
              { icon: <Activity size={17} />, title: "Activity events", body: `${selected.activity_events_24h} events`, detail: selected.last_activity ? `${selected.last_activity.state} · ${formatDate(selected.last_activity.observed_at)}` : "No activity observations" },
              { icon: <AppWindow size={17} />, title: "Applications", body: asMinutes(selected.app_seconds_24h), detail: `${selected.app_intervals_24h} recorded intervals` },
              { icon: <ShieldCheck size={17} />, title: "Websites", body: asMinutes(selected.website_seconds_24h), detail: `${selected.website_intervals_24h} recorded intervals` },
              { icon: <Camera size={17} />, title: "Employee screenshots", body: selected.screenshot_permission ? `${selected.employee_screenshots_completed_24h ?? 0} captures` : "Restricted", detail: "Completed, permission-gated employee captures (24h)" },
            ].map(x => <div key={x.title} style={{ padding: 13, border: "1px solid #e7e0d7", borderRadius: 10 }}><div style={{ display: "flex", gap: 7, alignItems: "center", color: "#65748a", fontSize: 12 }}>{x.icon}{x.title}</div><div style={{ fontSize: 19, fontWeight: 700, marginTop: 8 }}>{x.body}</div><div style={{ color: "#69758a", fontSize: 11, marginTop: 3 }}>{x.detail}</div></div>)}
          </div>
          <div style={{ padding: 12, background: "#f5f5f3", borderRadius: 9, fontSize: 13 }}><strong>Screen companion:</strong> {!selected.live_screen_permission ? "Requires live-screen permission" : selected.employee_live_session_status ? `Latest employee session: ${selected.employee_live_session_status}` : "No employee screen-sharing session requested"}. Live screen requires the existing authorization and employee consent flow; enrollment does not start sharing.</div>
          <nav style={{ display: "flex", gap: 12, flexWrap: "wrap", marginTop: 16, fontSize: 13 }}><Link href="/monitoring/activity" style={{ color: "#1d4ed8" }}>Activity timeline</Link><Link href="/monitoring/applications" style={{ color: "#1d4ed8" }}>Applications</Link><Link href="/monitoring/websites" style={{ color: "#1d4ed8" }}>Websites</Link><Link href="/monitoring/screenshots" style={{ color: "#1d4ed8" }}>Screenshots</Link><Link href="/monitoring/live-wall" style={{ color: "#1d4ed8" }}>Screen companion</Link></nav>
        </>}
      </section>
    </div>
    <p style={{ fontSize: 12, color: "#69758a", marginTop: 14 }}>Only stored device readings are displayed. Application/website time is not a productivity score. Screenshot totals and companion sessions are employee-level (a separate approved desktop-agent identity), not per-device claims; all capture and live-screen permissions remain separate.</p>
  </main>;
}
