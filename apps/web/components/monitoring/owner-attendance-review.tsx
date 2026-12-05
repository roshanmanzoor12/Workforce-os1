"use client";
import styles from "@/components/attendance/attendance-ui.module.css";
import { useState } from "react";
import { useWorkspace } from "@/contexts/workspace-context";
import { api } from "@/lib/api/client";
import { getAuthSession } from "@/lib/auth/session";

type Item = { employee_id: string; employee_name: string; review_state: string; attendance_status: string | null;
  worked_minutes: number | null; break_minutes: number | null; scheduled_minutes: number | null;
  shift_timezone: string | null; shift_start: string | null; shift_end: string | null; check_in_at: string | null; check_out_at: string | null };
type Report = { day: string; checked_at: string; scope: string; has_more: boolean; items: Item[]; notice: string };
const labels: Record<string, string> = { schedule_unavailable: "Schedule unavailable", recorded_excused: "Recorded leave / holiday",
  not_scheduled: "Not scheduled", shift_not_due: "Shift not due", review_missing_check_in: "Review missing check-in",
  recorded_closed: "Recorded closed", recorded_open: "Open attendance record" };
const mins = (v: number | null) => v == null ? "—" : `${Math.floor(v/60)}h ${v%60}m`;
export function OwnerAttendanceReview({day}: {day: string}) {
  const {workspaceId,user,isOwner,navigationView,effectivePermissions} = useWorkspace();
  if (!workspaceId || !user || !isOwner || navigationView !== "owner" || !effectivePermissions.includes("attendance.all.read")) return null;
  return <Review key={`${workspaceId}:${user.id}:${day}`} workspaceId={workspaceId} userId={user.id} day={day} />;
}
function Review({workspaceId,userId,day}: {workspaceId:string;userId:string;day:string}) {
  const [report,setReport]=useState<Report|null>(null),[error,setError]=useState(""),[busy,setBusy]=useState(false),[offset,setOffset]=useState(0);
  async function load(page=0) {
    if (busy) return;
    setBusy(true);setError("");setReport(null);
    try {
      const auth=getAuthSession();if(auth?.user?.id!==userId || !auth.accessToken)throw new Error("Login unavailable");
      const result=await api.get<Report>(`/workspaces/${workspaceId}/agent-runtime/owner-attendance-review?day=${encodeURIComponent(day)}&limit=50&offset=${page}`,{token:auth.accessToken,retryOnUnauthorized:false});
      if(result.day!==day || result.scope!=="owner_attendance_review" || !Array.isArray(result.items) || getAuthSession()?.user?.id!==userId)throw new Error("Review unavailable");
      setReport(result);setOffset(page);
    } catch {setError("Attendance review unavailable. Check owner access and workspace schema.");} finally {setBusy(false);}
  }
  return <section aria-label="Scheduled attendance review" className={styles.card}>
    <h2 className={styles.title}>Scheduled attendance review</h2>
    <p className={styles.muted}>Assigned-device employees · published shift and recorded attendance only. Missing check-in is a review item, not proof of absence. Signed-in time is not paid work.</p>
    <button type="button" className="ma-btn ma-btn-white" disabled={busy || !day} onClick={()=>void load(0)}>{busy?"Loading…":"Load review"}</button>
    {error && <p className={styles.error} role="alert">{error}</p>}
    {report && <><p style={{fontSize:12,marginTop:8}}>As of {new Date(report.checked_at).toLocaleString()} · {report.notice}</p>
      <div className={styles.tableWrap}><table style={{width:"100%",fontSize:13,textAlign:"left",borderCollapse:"collapse"}}>
        <thead><tr>{["Employee","Published shift","Recorded status","Review","Recorded work","Recorded break"].map(h=><th key={h} scope="col" style={{padding:8,borderBottom:"1px solid #cbd5e1"}}>{h}</th>)}</tr></thead>
        <tbody>{report.items.map(row=><tr key={row.employee_id}>{[row.employee_name,row.shift_start && row.shift_end ? `${row.shift_start.slice(0,5)}–${row.shift_end.slice(0,5)} (${row.shift_timezone || "unknown zone"})` : "—",row.attendance_status || "No record",labels[row.review_state] || "Unknown",mins(row.worked_minutes),mins(row.break_minutes)].map((v,i)=><td key={i} style={{padding:8,borderBottom:"1px solid #e2e8f0"}}>{v}</td>)}</tr>)}</tbody>
      </table>{!report.items.length && <p>No eligible employees on this page.</p>}</div>
      <div style={{display:"flex",gap:8,marginTop:10}}><button type="button" className="ma-btn ma-btn-white" disabled={busy || offset===0} onClick={()=>void load(Math.max(0,offset-50))}>Previous</button><button type="button" className="ma-btn ma-btn-white" disabled={busy || !report.has_more} onClick={()=>void load(offset+50)}>Next</button></div></>}
  </section>;
}
