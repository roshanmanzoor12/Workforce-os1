"use client";
import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api/client";
import { getAuthSession } from "@/lib/auth/session";
import { useWorkspace } from "@/contexts/workspace-context";

type Report = {report_revision?:string; coverage_note:string; sections:Record<string,unknown>};
function record(value:unknown):Record<string,unknown> {return value!==null && typeof value==="object" && !Array.isArray(value)?value as Record<string,unknown>:{};}
function text(value:unknown):string {return value===null||value===undefined?"—":String(value);}
function Rows({items,fields}:{items:unknown;fields:string[]}) {
  const rows=Array.isArray(items)?items.map(record):[];
  if(!rows.length)return <p>No matching records in the selected period.</p>;
  return <div style={{overflowX:"auto"}}><table style={{width:"100%",borderCollapse:"collapse"}}><thead><tr>{fields.map(f=><th key={f} style={{textAlign:"left",padding:8}}>{f.replaceAll("_"," ")}</th>)}</tr></thead><tbody>{rows.map((row,i)=><tr key={i}>{fields.map(f=><td key={f} style={{padding:8,borderTop:"1px solid #ddd",overflowWrap:"anywhere"}}>{text(row[f])}</td>)}</tr>)}</tbody></table></div>;
}
function Details({value,screen}:{value:unknown;screen:boolean}) {
  const section=record(value);
  if(section.state!=="available")return <p>{text(section.note)}</p>;
  if(screen)return <>{["live_sessions","screenshot_requests"].map(key=>{const item=record(section[key]);return <section key={key}><h3>{key.replaceAll("_"," ")}</h3><p>{text(item.note)}</p>{item.state==="available"&&<><Rows items={item.items} fields={key==="live_sessions"?["recorded_status","requested_at","accepted_at","started_at","ended_at","expires_at","desktop_id","session_id"]:["recorded_status","requested_at","completed_at","desktop_id","request_id"]}/>{item.truncated===true&&<p>Showing 40 most recent records. Shorten the period for more detail.</p>}</>}</section>;})}</>;
  return <><p>{text(section.note)}</p>{["applications","websites"].map(key=>{const item=record(section[key]);return <section key={key}><h3>{key}</h3><p>Recorded intervals: {text(item.total_intervals)} · Recorded seconds: {text(item.total_seconds)}</p><Rows items={item[key==="applications"?"top_apps":"top_websites"]} fields={["name","duration_seconds","event_count"]}/></section>;})}</>;
}
function EmployeeReport({workspaceId}:{workspaceId:string}) {
  const [employee,setEmployee]=useState("");
  const [scope,setScope]=useState<"self"|"workspace">("self");
  const [start,setStart]=useState(""); const [end,setEnd]=useState("");
  const [usage,setUsage]=useState(false); const [history,setHistory]=useState(false);
  const [review,setReview]=useState(false);
  const [savedHistory,setSavedHistory]=useState(false);
  const [occupation,setOccupation]=useState("");
  const [rules,setRules]=useState("");
  const [threshold,setThreshold]=useState("300");
  const [report,setReport]=useState<Report|null>(null);
  const [error,setError]=useState(""); const [busy,setBusy]=useState(false);
  const alive=useRef(true);
  useEffect(()=>{alive.current=true;return()=>{alive.current=false;};},[]);
  async function run(pdf:boolean) {
    setError(""); setReport(null);
    const auth=getAuthSession();
    if (!auth?.user?.id || !auth.accessToken) {setError("Sign in again.");return;}
    if (!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(employee.trim()) || !start || !end) {setError("Enter an employee ID and date range.");return;}
    const a=new Date(start), b=new Date(end);
    if (!Number.isFinite(+a)||!Number.isFinite(+b)||+b<=+a||+b-+a>31*86400000) {setError("Choose a valid range of at most 31 days.");return;}
    setBusy(true);
    const options={token:auth.accessToken,retryOnUnauthorized:false};
    const current=()=>alive.current && getAuthSession()?.user?.id===auth.user?.id && getAuthSession()?.accessToken===auth.accessToken;
    try {
      let occupation_review: {occupation:string;rules:{kind:"application"|"website";name:string;classification:"work_related"|"non_work_related"}[];review_threshold_seconds:number}|null=null;
      if(review){
        if(scope!=="workspace")throw new Error("Occupation review requires workspace scope.");
        const parsed=rules.split(/\r?\n/).filter(line=>line.trim()).map((line,i):{kind:"application"|"website";name:string;classification:"work_related"|"non_work_related"}=>{
          const fields=line.split("|").map(value=>value.trim());const [kind,name,classification]=fields;
          if(fields.length!==3||(kind!=="application"&&kind!=="website")||!name||(classification!=="work_related"&&classification!=="non_work_related"))throw new Error(`Invalid rule on line ${i+1}.`);
          return {kind,name,classification};
        });
        const seconds=Number(threshold);
        if(!occupation.trim()||occupation.trim().length>150||parsed.length<1||parsed.length>100||!Number.isInteger(seconds)||seconds<60||seconds>86400)throw new Error("Enter the current job title, 1–100 rules and a 60–86400 second threshold.");
        occupation_review={occupation:occupation.trim(),rules:parsed,review_threshold_seconds:seconds};
      }
      const payload={employee_id:employee.trim(),scope,start_at:a.toISOString(),end_at:b.toISOString(),include_usage_details:usage,include_screen_history:history,include_policy_review_history:savedHistory,occupation_review};
      const route=`/workspaces/${workspaceId}/reports/employee-intelligence`;
      if(pdf) {
        const blob=await api.post<Blob>(route,payload,{...options,responseType:"blob",query:{format:"pdf"}});
        if (!current()) return;
        if (blob.type !== "application/pdf") throw new Error("Unexpected export format.");
        const url=URL.createObjectURL(blob); const link=document.createElement("a"); link.href=url;link.download="workforceos-employee-intelligence.pdf";link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
      } else {const result=await api.post<Report>(route,payload,options);if(current())setReport(result);}
    } catch(e) {if(current())setError(e instanceof Error?e.message:"Report failed.");}
    finally {if(alive.current)setBusy(false);}
  }
  return <main style={{maxWidth:1100,margin:"24px auto",padding:24}}>
    <a href="/reports">← Reports</a><h1>Employee Intelligence</h1>
    <p>Existing authorized attendance, productivity, monitoring summary and current device health. All four permissions are required. Team-scoped reports are not enabled in this release.</p>
    <form onSubmit={e=>{e.preventDefault();void run(false);}} style={{display:"grid",gap:12,maxWidth:600}}>
      <label>Employee record UUID <input required value={employee} disabled={busy} onChange={e=>{setEmployee(e.target.value);setReport(null);}} /></label>
      <label>Scope <select value={scope} disabled={busy} onChange={e=>{setScope(e.target.value==="workspace"?"workspace":"self");setHistory(false);setReview(false);setSavedHistory(false);setReport(null);}}><option value="self">Self</option><option value="workspace">Workspace (permission required)</option></select></label>
      <label>Start (local time) <input type="datetime-local" required value={start} disabled={busy} onChange={e=>{setStart(e.target.value);setReport(null);}} /></label>
      <label>End (local time) <input type="datetime-local" required value={end} disabled={busy} onChange={e=>{setEnd(e.target.value);setReport(null);}} /></label>
      <label><input type="checkbox" checked={usage} disabled={busy} onChange={e=>{setUsage(e.target.checked);setReport(null);}}/> Include named application and domain summaries (additional permission required)</label>
      <label><input type="checkbox" checked={history} disabled={busy||scope!=="workspace"} onChange={e=>{setHistory(e.target.checked);setReport(null);}}/> Include authorized screen-session and screenshot request history (workspace owner only)</label>
      <label><input type="checkbox" checked={review} disabled={busy||scope!=="workspace"} onChange={e=>{setReview(e.target.checked);setReport(null);}}/> Include occupation review (workspace owner only)</label>
      <label><input type="checkbox" checked={savedHistory} disabled={busy||scope!=="workspace"} onChange={e=>{setSavedHistory(e.target.checked);setReport(null);}}/> Include saved policy review history (workspace owner only; current status)</label>
      {review&&<fieldset style={{display:"grid",gap:10}}><legend>Report-time occupation rules</legend>
        <label>Current job title <input required maxLength={150} value={occupation} disabled={busy} onChange={e=>{setOccupation(e.target.value);setReport(null);}}/></label>
        <label>Review threshold (seconds) <input required type="number" min={60} max={86400} value={threshold} disabled={busy} onChange={e=>{setThreshold(e.target.value);setReport(null);}}/></label>
        <label>Exact rules: kind | name | classification<textarea required rows={6} value={rules} disabled={busy} placeholder={"application | excel.exe | work_related\nwebsite | example.com | work_related"} onChange={e=>{setRules(e.target.value);setReport(null);}} style={{display:"block",width:"100%"}}/></label>
        <p>Rules are not saved policies. Unmatched usage remains unclassified. Review candidates are not proof of misconduct.</p>
      </fieldset>}
      <p>History includes recorded outcomes, not a live stream or screenshot images.</p>
      <div style={{display:"flex",gap:8}}><button className="button button--primary" disabled={busy} type="submit">Generate report</button><button className="button button--outline" disabled={busy} type="button" onClick={()=>void run(true)}>Download PDF</button></div>
    </form>
    {busy&&<p role="status">Loading authorized report…</p>}{error&&<p role="alert">{error}</p>}
    {report&&<section><p>Report revision: {report.report_revision??"R3"}</p><p>{report.coverage_note}</p>{Object.entries(report.sections).map(([key,value])=><details key={key} open><summary>{key.replaceAll("_"," ")}</summary>{key==="usage_details"||key==="screen_history"?<Details value={value} screen={key==="screen_history"}/>:<pre style={{whiteSpace:"pre-wrap",overflowWrap:"anywhere"}}>{JSON.stringify(value,null,2)}</pre>}</details>)}</section>}
  </main>;
}
export default function Page(){const {workspaceId,user}=useWorkspace();return workspaceId&&user?.id?<EmployeeReport key={`${workspaceId}:${user.id}`} workspaceId={workspaceId}/>:<p>Sign in and select a workspace.</p>;}
