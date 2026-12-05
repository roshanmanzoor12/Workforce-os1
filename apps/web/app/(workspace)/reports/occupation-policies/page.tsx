"use client";
import {useEffect,useRef,useState} from "react";
import {api} from "@/lib/api/client";
import {getAuthSession} from "@/lib/auth/session";
import {useWorkspace} from "@/contexts/workspace-context";

type Rule={kind:"application"|"website";name:string;classification:"work_related"|"non_work_related"};
type Policy={id:string;occupation:string;version:number;enabled:boolean;rules:Rule[];threshold:number;published_at:string};
type Decision={id:string;from_status:string;to_status:string;decided_at:string;decided_by:string};
type Alert={id:string;employee_id:string;policy_id:string;kind:string;name:string;duration_seconds:number;event_count:number;status:"open"|"acknowledged"|"resolved";start_at:string;end_at:string;created_at:string;history:Decision[]};
type AlertPage={items:Alert[];next_offset:number|null};
function parseRules(value:string):Rule[]{
 const result=value.split(/\r?\n/).filter(x=>x.trim()).map((line,index):Rule=>{
  const fields=line.split("|").map(x=>x.trim());const [kind,name,classification]=fields;
  if(fields.length!==3||(kind!=="application"&&kind!=="website")||!name||(classification!=="work_related"&&classification!=="non_work_related"))throw new Error(`Invalid rule on line ${index+1}.`);
  return {kind,name,classification};
 });
 if(result.length<1||result.length>100)throw new Error("Enter 1–100 explicit rules.");
 return result;
}
function checkedUUID(value:string):string{const s=value.trim();if(!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(s))throw new Error("Enter a valid employee record UUID.");return s;}
function WorkspacePolicies({workspaceId}:{workspaceId:string}){
 const [occupation,setOccupation]=useState("");const [policy,setPolicy]=useState<Policy|null>(null);const [loaded,setLoaded]=useState(false);
 const [enabled,setEnabled]=useState(true);const [rules,setRules]=useState("");const [threshold,setThreshold]=useState("300");
 const [employee,setEmployee]=useState("");const [start,setStart]=useState("");const [end,setEnd]=useState("");
 const [alerts,setAlerts]=useState<Alert[]>([]);const [nextOffset,setNextOffset]=useState<number|null>(null);const [historyLoaded,setHistoryLoaded]=useState(false);
 const [busy,setBusy]=useState(false);const [error,setError]=useState("");const [message,setMessage]=useState("");const alive=useRef(true);const inFlight=useRef(false);
 const base=`/workspaces/${workspaceId}/reports`;
 useEffect(()=>{alive.current=true;return()=>{alive.current=false;};},[]);
 function loadInto(p:Policy|null){setPolicy(p);setRules(p?p.rules.map(r=>`${r.kind} | ${r.name} | ${r.classification}`).join("\n"):"");setThreshold(String(p?.threshold??300));setEnabled(p?.enabled??true);setLoaded(true);}
 async function execute(task:(options:{token:string;retryOnUnauthorized:false},current:()=>boolean)=>Promise<void>){
  if(inFlight.current)return;
  const session=getAuthSession();const token=session?.accessToken;const uid=session?.user?.id;
  if(!token||!uid){setError("Sign in again.");return;}
  const current=()=>alive.current&&getAuthSession()?.user?.id===uid&&getAuthSession()?.accessToken===token;
  inFlight.current=true;setBusy(true);setError("");setMessage("");
  try{await task({token,retryOnUnauthorized:false},current);}catch(e){if(current())setError(e instanceof Error?e.message:"Request failed.");}
  finally{inFlight.current=false;if(alive.current)setBusy(false);}
 }
 function requireOccupation(){const value=occupation.trim();if(!value||value.length>150)throw new Error("Enter the current occupation.");return value;}
 function load(){void execute(async(opts,current)=>{const value=requireOccupation();const data=await api.get<{policy:Policy|null}>(`${base}/occupation-policies`,{...opts,query:{occupation:value}});if(current()){loadInto(data.policy);setMessage(data.policy?`Loaded revision ${data.policy.version}.`:"No published policy; create the first revision.");}});}
 function publish(){void execute(async(opts,current)=>{if(!loaded)throw new Error("Load the current policy first.");const seconds=Number(threshold);if(!Number.isInteger(seconds)||seconds<60||seconds>86400)throw new Error("Threshold must be 60–86400 seconds.");const data=await api.post<{policy:Policy}>(`${base}/occupation-policies`,{occupation:requireOccupation(),expected_revision:policy?.id??null,enabled,rules:parseRules(rules),review_threshold_seconds:seconds},opts);if(current()){loadInto(data.policy);setMessage(`Published immutable revision ${data.policy.version}.`);}});}
 async function loadHistory(opts:{token:string;retryOnUnauthorized:false},current:()=>boolean,offset:number){const id=checkedUUID(employee);const data=await api.get<AlertPage>(`${base}/occupation-policy-alerts`,{...opts,query:{employee_id:id,offset}});if(current()){setAlerts(old=>offset===0?data.items:[...old,...data.items.filter(a=>!old.some(b=>b.id===a.id))]);setNextOffset(data.next_offset);setHistoryLoaded(true);}}
 function run(){void execute(async(opts,current)=>{if(!policy?.enabled)throw new Error("Load an enabled published policy.");const a=new Date(start),b=new Date(end);if(!Number.isFinite(+a)||!Number.isFinite(+b)||+b<=+a||+b-+a>31*86400000||+b>Date.now())throw new Error("Choose a completed range of at most 31 days.");const data=await api.post<{created_alerts:number}>(`${base}/occupation-policy-reviews`,{employee_id:checkedUUID(employee),policy_id:policy.id,start_at:a.toISOString(),end_at:b.toISOString()},opts);if(current()){setMessage(`Review completed: ${data.created_alerts} new candidates. Existing identical windows were not duplicated.`);await loadHistory(opts,current,0);}});}
 function decide(alert:Alert,action:"acknowledge"|"resolve"){void execute(async(opts,current)=>{if(alert.status==="resolved")return;await api.post(`${base}/occupation-policy-alerts/${alert.id}/decision`,{employee_id:checkedUUID(employee),expected_status:alert.status,action},opts);if(current()){setMessage("Review status updated and audit history recorded.");await loadHistory(opts,current,0);}});}
 return <main style={{maxWidth:1100,margin:"24px auto",padding:24}}>
  <a href="/reports/occupation-review">← Occupation review</a><h1>Published occupation policies</h1>
  <p>Workspace-owner policies and human review of previously authorized aggregate usage. No new collection, automatic discipline or screenshot capture. Each publication creates a new version.</p>
  <section style={{display:"grid",gap:12,maxWidth:760}}>
   <h2>Policy publication</h2><label>Exact current job title <input value={occupation} disabled={busy} maxLength={150} onChange={e=>{setOccupation(e.target.value);setLoaded(false);setPolicy(null);setRules("");}}/></label>
   <button type="button" disabled={busy||!occupation.trim()} onClick={load}>Load current policy</button>
   {loaded&&<><p>{policy?`Current revision ${policy.version} · ${policy.enabled?"enabled":"disabled"}`:"First policy revision"}</p><label><input type="checkbox" checked={enabled} disabled={busy} onChange={e=>setEnabled(e.target.checked)}/> Enabled for explicit reviews</label>
   <label>Review threshold seconds <input type="number" min={60} max={86400} value={threshold} disabled={busy} onChange={e=>setThreshold(e.target.value)}/></label>
   <label>Rules (kind | exact name | classification)<textarea rows={8} style={{display:"block",width:"100%",fontFamily:"monospace"}} value={rules} disabled={busy} onChange={e=>setRules(e.target.value)}/></label><p>Use application or website, work_related or non_work_related. Unknown entries stay unclassified.</p>
   <button type="button" disabled={busy} onClick={publish}>Publish new revision</button></>}
  </section>
  <section style={{display:"grid",gap:12,maxWidth:760,marginTop:24}}><h2>Run explicit review and load candidates</h2><label>Employee record UUID <input value={employee} disabled={busy} onChange={e=>{setEmployee(e.target.value);setAlerts([]);setNextOffset(null);setHistoryLoaded(false);}}/></label><label>Start local time <input type="datetime-local" value={start} disabled={busy} onChange={e=>setStart(e.target.value)}/></label><label>End local time <input type="datetime-local" value={end} disabled={busy} onChange={e=>setEnd(e.target.value)}/></label><p>Uses the current published revision, not unsaved edits. Only existing top-ten usage summaries are evaluated.</p><button type="button" disabled={busy||!policy?.enabled} onClick={run}>Run review and save candidates</button><button type="button" disabled={busy} onClick={()=>void execute((opts,current)=>loadHistory(opts,current,0))}>Load employee review history</button></section>
  {error&&<p role="alert">{error}</p>}{message&&<p role="status">{message}</p>}
  {historyLoaded&&<section style={{marginTop:24}}><h2>Persistent review candidates</h2>{alerts.length===0&&<p>No candidates for this employee.</p>}{alerts.map(a=><article key={a.id} style={{padding:16,border:"1px solid #ccc",marginBottom:12,borderRadius:8,overflowWrap:"anywhere"}}><strong>{a.kind}: {a.name}</strong><p>{a.duration_seconds}s · {a.event_count} intervals · {a.status}</p><p>{new Date(a.start_at).toLocaleString()} – {new Date(a.end_at).toLocaleString()}</p><p>Policy revision ID: {a.policy_id}</p>{a.status==="open"&&<button type="button" disabled={busy} onClick={()=>decide(a,"acknowledge")}>Acknowledge for review</button>}{a.status==="acknowledged"&&<button type="button" disabled={busy} onClick={()=>decide(a,"resolve")}>Resolve after human review</button>}<details><summary>Decision audit history</summary>{a.history.length?a.history.map(h=><p key={h.id}>{h.from_status} → {h.to_status} · {new Date(h.decided_at).toLocaleString()} · {h.decided_by}</p>):<p>No decisions recorded.</p>}</details></article>)}{nextOffset!==null&&<button disabled={busy} onClick={()=>void execute((opts,current)=>loadHistory(opts,current,nextOffset))}>Load more</button>}</section>}
 </main>;
}
export default function Page(){const {workspaceId,user}=useWorkspace();return workspaceId&&user?.id?<WorkspacePolicies key={`${workspaceId}:${user.id}`} workspaceId={workspaceId}/>:<p>Sign in and select a workspace.</p>;}
