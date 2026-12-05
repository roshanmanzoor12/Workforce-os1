"use client";
import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { OneClickPairButton } from "@/components/devices/OneClickPairButton";
import { useWorkspace } from "@/contexts/workspace-context";
import { deviceSetupService, type DeviceSetupInvitation } from "@/services/device-setup.service";

const box: React.CSSProperties = { border: "1px solid #e4dcd0", borderRadius: 12, padding: 20, background: "#fffdf9" };
const button: React.CSSProperties = { padding: "10px 14px", background: "#222", color: "white", borderRadius: 8, cursor: "pointer" };
export default function MyDeviceInvitationsPage() {
  const { workspaceId } = useWorkspace();
  const [invitations, setInvitations] = useState<DeviceSetupInvitation[]>([]);
  const [secret, setSecret] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const refresh = useCallback(async()=>{ if (!workspaceId) return; const r = await deviceSetupService.listMine(workspaceId); setInvitations(r.invitations); },[workspaceId]);
  useEffect(()=>{ refresh().catch(e=>setError(e?.message || "Unable to load invitations")); },[refresh]);
  const act = async(i: DeviceSetupInvitation, action: "accept"|"issueCode")=>{
    if (!workspaceId) return;
    setBusy(true); setError(""); setSecret("");
    try {
      if(action==="accept") await deviceSetupService.accept(workspaceId,i.id);
      else { const r=await deviceSetupService.issueCode(workspaceId,i.id); setSecret(r.activation_code); }
      await refresh();
    } catch (e: unknown) { setError(e instanceof Error && e.message ? e.message : "Action failed");} finally{setBusy(false);}
  };
  return <main style={{ padding: 24, margin: "0 auto", maxWidth: 950, display: "grid", gap: 16, color: "#17243a" }}>
    <header><Link href="/devices">← Devices</Link><h1 style={{fontSize:28,fontWeight:750}}>My device installation invitations</h1><p>Only approved Workforce OS deployment methods are supported. Your employer must disclose the monitoring policy.</p></header>
    {error&&<div role="alert" style={{...box,color:"#a33"}}>{error}</div>}
    {secret&&<div style={box}><strong>Your one-time enrollment code</strong><p>Copy this now; it is shown only once and expires after 30 minutes. Do not share or store in a public location.</p><textarea style={{width:"100%",padding:12}} readOnly rows={2} value={secret}/><button style={button} onClick={()=>navigator.clipboard.writeText(secret)}>Copy code</button><p>Run the existing agent&apos;s approved enrollment flow on this Windows PC and enter the code when prompted. The code alone does not install software.</p></div>}
    {invitations.length===0&&<div style={box}>No invitations for your account in this workspace.</div>}
    {invitations.map(i=><section style={box} key={i.id}><h2 style={{fontSize:20,fontWeight:700}}>{i.job_function} — Device setup</h2>
      <p>Status: <strong>{i.status}</strong> · Expires {new Date(i.expires_at).toLocaleString()}</p>
      <p>Installation: {i.installation_method === "managed"?"Company-managed IT deployment":"Employee-approved installer"}</p>
      <p>Monitoring starts only under the workspace&apos;s disclosed policy and authenticated session requirements. Live-screen permissions remain separate.</p>
      {i.status==="invited"&&<button disabled={busy} style={button} onClick={()=>act(i,"accept")}>Accept invitation</button>}
      {i.status==="accepted"&&<p>Awaiting owner approval. Ask your workspace admin to approve in Device Setup.</p>}
      {/* WORKFORCEOS_RETRY_CONTROL_V2: show approved or unused issued invitation retry */}
      {!i.enrolled_at && (i.status === "approved" || i.status === "code_issued") && workspaceId && (
        <OneClickPairButton
          workspaceId={workspaceId}
          inviteId={i.id}
          issued={i.status === "code_issued"}
          recoveryAuthorized={Boolean(i.recovery_authorized_device_uuid)}
          pendingConfirmation={Boolean(i.registered_device_uuid && i.recovery_pending_expires_at && !i.recovery_confirmed_at)}
          retryCount={i.retry_count ?? 0}
        />
      )}
      {i.enrolled_at ? <p style={{ color: "#166534", fontWeight: 650 }}>Computer enrolled on {new Date(i.enrolled_at).toLocaleString()}. Check device reporting under the owner&apos;s monitoring dashboard.</p> : i.status==="code_issued"&&<p>If a previous enrollment failed, use the Retry enrollment action above only when no other attempt is running. If this PC is already registered, contact the owner to review its assignment. Never reset the device identity.</p>}
    </section>)}
    <p><strong>Windows installation:</strong> A signed Workforce OS installer must be provided by your IT administrator. This interface intentionally does not trigger an unverified executable download or silently install software.</p>
  </main>;
}
