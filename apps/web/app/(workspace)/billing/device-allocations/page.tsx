"use client";
import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api/client";
import { getAuthSession } from "@/lib/auth/session";
import { useWorkspace } from "@/contexts/workspace-context";

type WorkspaceBudget = {workspace_id:string;name:string;registered:number;limit:number|null};
type State = {revision:number;allocation_enabled:boolean;account_limit:number|null;billing_exempt:boolean;subscription_active:boolean;reserved:number|null;workspaces:WorkspaceBudget[]};
function Allocations() {
  const [state,setState]=useState<State|null>(null);
  const [draft,setDraft]=useState<Record<string,string>>({});
  const [error,setError]=useState(""); const [busy,setBusy]=useState(false);
  const alive=useRef(true); const inFlight=useRef(false);
  useEffect(()=>{alive.current=true;return()=>{alive.current=false;};},[]);
  function accept(result:State){setState(result);setDraft(Object.fromEntries(result.workspaces.map(w=>[w.workspace_id,String(Math.max(w.registered,w.limit??0))])));}
  async function run(save:boolean){
    if(inFlight.current)return;
    const auth=getAuthSession(); if(!auth?.user?.id||!auth.accessToken){setError("Sign in again.");return;}
    const same=()=>alive.current&&getAuthSession()?.user?.id===auth.user?.id&&getAuthSession()?.accessToken===auth.accessToken;
    if(save&&(!state||!valid)){setError("Review workspace limits before saving.");return;}
    inFlight.current=true;setBusy(true);setError("");
    if(!save)setState(null);
    try {
      const options={token:auth.accessToken,retryOnUnauthorized:false};
      const result=save&&state ? await api.put<State>("/billing/device-allocations",{expected_revision:state.revision,allocations:state.workspaces.map(w=>({workspace_id:w.workspace_id,limit:Number(draft[w.workspace_id])}))},options):await api.get<State>("/billing/device-allocations",options);
      if(same())accept(result);
    }catch(e){if(same())setError(e instanceof Error?e.message:"Allocation request failed. Reload before retrying.");}
    finally {inFlight.current=false;if(alive.current)setBusy(false);}
  }
  const total=state?.workspaces.reduce((sum,w)=>sum+Number(draft[w.workspace_id]??NaN),0)??0;
  const valid=!!state&&state.subscription_active&&!state.billing_exempt&&state.account_limit!==null&&total<=state.account_limit&&state.workspaces.every(w=>{const v=draft[w.workspace_id];return typeof v==="string"&&/^\d+$/.test(v)&&Number.isSafeInteger(Number(v))&&Number(v)>=w.registered&&Number(v)<=1000000;});
  return <main style={{maxWidth:900,margin:"24px auto",padding:24}}><a href="/billing/device-capacity">Account device capacity</a><h1>Workspace device allocations</h1><p>Optional owner-controlled seat budgets. Existing devices retain seats; unallocated new workspaces receive no new seats after activation. Changes never revoke devices.</p><button disabled={busy} onClick={()=>void run(false)}>Load current allocations</button>{error&&<p role="alert">{error}</p>}{state&&<><p>Account limit: {state.account_limit??"Exempt or unconfigured"} · Revision {state.revision} · {state.allocation_enabled?"Allocations enabled":"Shared account capacity"}</p><p>Saved reserved seats: {state.reserved??"Not enabled"}. Proposed total: {total}</p>{state.workspaces.map(w=><div key={w.workspace_id} style={{margin:"12px 0"}}><label>{w.name} — {w.registered} registered <input type="number" min={w.registered} max={1000000} step={1} disabled={busy} value={draft[w.workspace_id]??""} onChange={e=>setDraft(old=>({...old,[w.workspace_id]:e.target.value}))}/></label></div>)}<button disabled={busy||!valid} onClick={()=>{if(window.confirm("Publish these workspace seat limits? New workspaces will need an allocation before new enrollment."))void run(true);}}>Publish allocations</button></>}</main>;
}
export default function Page(){const {user}=useWorkspace();return user?.id?<Allocations key={user.id}/>:<p>Sign in to manage your billing account.</p>;}
