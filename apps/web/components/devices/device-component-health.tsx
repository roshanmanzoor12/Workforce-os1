"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Activity, ArrowLeft, ChevronLeft, ChevronRight, Clock3, Info, Laptop2, RefreshCw, ShieldCheck, Wifi, WifiOff } from "lucide-react";
import { exactItems, selection } from "./health-selection";
import styles from "./device-component-health.module.css";
import { useWorkspace } from "@/contexts/workspace-context";
import { api } from "@/lib/api/client";
import { getAuthSession } from "@/lib/auth/session";
import { runtimeLogoutPending } from "@/lib/workspace/runtime-logout";
import { deviceLabel, receiptLabel, snapshotFresh, stamp } from "./health-evidence";

type Evidence = {state: string; last_received_at: string | null};
type Device = {device_id: string; hostname: string; agent_version: string | null; device_enabled: boolean; online: boolean; last_heartbeat_at: string | null; employee_active: boolean; desktop_matches: number; employee_runtime_fresh: boolean; disclosure_granted: boolean; observations: Record<"activity" | "applications" | "websites", Evidence>};
type Result = {generated_at: string; items: Device[]; has_more: boolean; scope: string};
const components = [["activity","Activity"],["applications","Applications"],["websites","Websites"]] as const;
function owns(userId: string) {return !runtimeLogoutPending() && getAuthSession()?.user?.id === userId;}
function Health({workspaceId,userId,selectedId}:{workspaceId:string;userId:string;selectedId:string|null}) {
  const [data,setData] = useState<Result|null>(null);
  const [error,setError] = useState("");
  const [offset,setOffset] = useState(0);
  const [refresh,setRefresh] = useState(0);
  const [busy,setBusy] = useState(true);
  const [received,setReceived] = useState(0);
  const [now,setNow] = useState(0);
  useEffect(() => {
    let disposed=false;
    setBusy(true); setData(null); setError("");
    async function load(){
      try {
        const auth=getAuthSession();
        if (!owns(userId) || !auth?.accessToken) throw new Error("Authentication unavailable");
        const query=new URLSearchParams({limit:selectedId ? "1" : "50",offset:String(selectedId ? 0 : offset)});
        if(selectedId) query.set("device_id",selectedId);
        const r=await api.get<Result>(`/workspaces/${workspaceId}/devices/component-health/summary?${query}`,{token:auth.accessToken,retryOnUnauthorized:false});
        if (!disposed && owns(userId)) {
          if (!Array.isArray(r.items) || !exactItems(r.items,selectedId) || !["all","self"].includes(r.scope) || !Number.isFinite(Date.parse(r.generated_at))) throw new Error("Invalid evidence");
          const t=performance.now();setReceived(t);setNow(t);setData(r);
        }
      } catch {if(!disposed && owns(userId)) setError("Device evidence unavailable. Check your access or sign in again.");}
      finally {if(!disposed) setBusy(false);}
    }
    void load(); return ()=>{disposed=true;};
  },[workspaceId,userId,selectedId,offset,refresh]);
  // Display expiration only: no periodic requests or background collection.
  useEffect(()=>{const t=window.setInterval(()=>{setNow(performance.now());if(!owns(userId))setData(null);},1000);return()=>window.clearInterval(t);},[userId]);
  const fresh=!!data && snapshotFresh(data.generated_at,received,now);
  function changePage(n:number){setData(null);setBusy(true);setOffset(n);}
  const refreshEvidence=()=>{setData(null);setBusy(true);setRefresh(x=>x+1);};
  return <main className={styles.page}>
    <div className={styles.breadcrumb}><Link href="/devices"><ArrowLeft size={15}/>Device assignments</Link><span>/</span><span>Component health</span></div>
    <header className={styles.heading}><div><h1 className="text-page-title">Device component health</h1><p className="text-page-description">{selectedId ? "Authorized evidence for the selected computer." : "Review authorized evidence for registered computers."} Registration, connectivity and current collection are separate.</p></div><div className={styles.actions}>{selectedId && <Link href="/devices/component-health" className="button button--outline">All devices</Link>}<button type="button" className="button button--primary" disabled={busy} onClick={refreshEvidence}><RefreshCw size={15}/>Refresh evidence</button></div></header>
    {busy && <section className="panel panel-body" role="status">Loading authorized device evidence…</section>}
    {error && <section className={styles.alert} role="alert"><Info size={18}/><div><strong>Evidence unavailable</strong><p>{error}</p></div></section>}
    {data && owns(userId) && <>
      <div className={styles.snapshot}><Clock3 size={15}/><span>Snapshot: {stamp(data.generated_at)}</span><span>· {data.scope === "all" ? "Workspace owner" : "Own devices"}</span></div>
      {!fresh && <section className={styles.alert} role="status"><Clock3 size={18}/><div><strong>Snapshot expired</strong><p>Refresh evidence to view current server records. No live status is inferred.</p></div></section>}
      {fresh && !data.items.length && <section className="panel panel-body"><h2 className="text-section-title">{selectedId ? "Device unavailable in your authorized scope" : "No registered devices"}</h2><p className="text-page-description">No matching authorized device evidence was returned. Check your workspace and permissions.</p></section>}
      {fresh && data.items.map(d=><section key={d.device_id} className={`panel ${styles.device}`}>
        <div className={styles.deviceHead}><span className={styles.deviceIcon}><Laptop2 size={25}/></span><div className={styles.identity}><h2>{d.hostname}</h2><p>Reported agent version: {d.agent_version ?? "Unknown"} · Not binary verification</p></div><span className={`badge ${d.device_enabled===true && d.online===true ? "badge--success" : d.device_enabled===false ? "badge--danger" : "badge--neutral"}`}>{d.device_enabled===true && d.online===true ? "Recent heartbeat" : d.device_enabled===false ? "Disabled / revoked" : d.device_enabled===true && d.online===false ? "Offline / stale" : "Unknown"}</span></div>
        <div className={styles.metrics}>
          <div><span className={styles.metricIcon}>{d.device_enabled===true && d.online===true ? <Wifi size={19}/> : <WifiOff size={19}/>}</span><dl><dt>Connectivity</dt><dd>{deviceLabel(d.device_enabled,d.online,fresh)}</dd><dd className={styles.detail}>Last heartbeat: {stamp(d.last_heartbeat_at)}</dd></dl></div>
          <div><span className={styles.metricIcon}><Laptop2 size={19}/></span><dl><dt>Registration & assignment</dt><dd>{d.device_enabled===true ? "Enabled registration" : d.device_enabled===false ? "Disabled / revoked" : "Unknown"}</dd><dd className={styles.detail}>{d.employee_active===true?"Active assignment":"Missing / inactive / unknown"} · {d.desktop_matches===1?"One matching enrollment":d.desktop_matches===0?"No matching enrollment":"Ambiguous / unknown enrollment"}</dd></dl></div>
          <div><span className={styles.metricIcon}><ShieldCheck size={19}/></span><dl><dt>Employee disclosure</dt><dd>{d.disclosure_granted===true?"Granted at snapshot":"Not granted / unknown"}</dd><dd className={styles.detail}>Not current collection permission</dd></dl></div>
          <div><span className={styles.metricIcon}><Activity size={19}/></span><dl><dt>Current collection</dt><dd>Not verified</dd><dd className={styles.detail}>{d.employee_runtime_fresh===true ? "Recent server work-session evidence — not local permission" : "No fresh server work-session evidence"}. Local checks still required.</dd></dl></div>
        </div>
        <div className={styles.evidence}><div className={styles.sectionHeading}><h3 className="text-section-title">Native component verification</h3><p>Installation and connectivity require different evidence.</p></div>
        <div className="table-container"><table className={`data-table ${styles.table}`}><thead><tr><th scope="col">Native component</th><th scope="col">Server evidence</th><th scope="col">Local verification</th></tr></thead><tbody>
        <tr><td><strong>Device Agent</strong></td><td>{deviceLabel(d.device_enabled,d.online,fresh)}</td><td>Binary and settings not verified</td></tr>
        <tr><td><strong>Pairing Bridge</strong></td><td>Not reported by this endpoint</td><td>Local verification required</td></tr>
        <tr><td><strong>Screen Companion</strong></td><td>No live-screen test</td><td>Separate employee approval required</td></tr>
        <tr><td><strong>Website Native Host</strong></td><td>Not reported by this endpoint</td><td>Installation and browser integration not verified</td></tr>
        </tbody></table></div></div>
        <div className={styles.evidence}><div className={styles.sectionHeading}><div><h3 className="text-section-title">Component evidence</h3><p>Historical server receipts are not live tracking or installed-binary proof.</p></div></div>
        <div className="table-container"><table className={`data-table ${styles.table}`}><thead><tr><th scope="col">Component</th><th scope="col">Evidence status</th><th scope="col">Last receipt</th></tr></thead><tbody>
        {components.map(([k,label])=>{const e=d.observations?.[k];return <tr key={k}><td><strong>{label}</strong></td><td><span className={styles.receipt}>{receiptLabel(e?.state,d.disclosure_granted,fresh)}</span></td><td>{d.disclosure_granted===true && ["recent_receipt","older_receipt"].includes(e?.state)?stamp(e?.last_received_at):"—"}</td></tr>;})}
        </tbody></table></div></div>
      </section>)}
      {!selectedId && <div className={styles.pagination}><button type="button" className="button button--outline button--sm" disabled={busy||offset===0} onClick={()=>changePage(Math.max(0,offset-50))}><ChevronLeft size={15}/>Previous</button><span>Page {Math.floor(offset/50)+1}</span><button type="button" className="button button--outline button--sm" disabled={busy||!fresh||!data.has_more||offset>=10000} onClick={()=>changePage(offset+50)}>Next<ChevronRight size={15}/></button></div>}
    </>}
    <section className={`panel ${styles.local}`}><span className={styles.metricIcon}><Info size={20}/></span><div><h2 className="text-section-title">Local verification required</h2><p>Agent, Pairing Bridge, Screen Companion binary integrity, collection configuration and Website Native Host installation are not verified by this API. The separate Phase 05A diagnostic is an offline report, not live status.</p><p>Screen sharing requires separate employee approval. This page cannot start tracking or screen capture.</p></div></section>
  </main>;
}
export default function DeviceComponentHealth(){
  const {workspaceId,user}=useWorkspace();
  const params=useSearchParams();
  if (!workspaceId || !user) return <p>Select an authenticated workspace.</p>;
  const chosen=selection(workspaceId,params.get("workspace_id"),params.get("device_id"));
  if(!chosen.valid) return <main className={styles.page}><section className="panel panel-body" role="alert"><h1 className="text-section-title">Device selection unavailable</h1><p className="text-page-description">This link belongs to another workspace or is invalid. Select a device again from the current workspace.</p><Link className="button button--outline" href="/devices">Return to device assignments</Link></section></main>;
  return <Health key={`${workspaceId}:${user.id}:${chosen.deviceId ?? "all"}`} workspaceId={workspaceId} userId={user.id} selectedId={chosen.deviceId}/>;
}
