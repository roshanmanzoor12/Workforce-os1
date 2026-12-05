"use client";
import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useWorkspace } from "@/contexts/workspace-context";
import { workspaceMembersService } from "@/services/workspace-members.service";
import { employeesService, type Employee } from "@/services/employees.service";
import { deviceManagementService, type DeviceCapacity } from "@/services/device-management.service";
import { deviceSetupService, type DeviceSetupInvitation } from "@/services/device-setup.service";
import type { WorkspaceMemberPublic } from "@/types/workspace-members";

const panel: React.CSSProperties = { background: "#fffdf9", border: "1px solid #e7dfd2", borderRadius: 12, padding: 20 };
const field: React.CSSProperties = { width: "100%", border: "1px solid #ddd7ce", borderRadius: 8, padding: "11px 12px", background: "white", color: "#1c273a" };
const btn: React.CSSProperties = { border: "1px solid #dcd5c9", borderRadius: 8, padding: "10px 14px", background: "white", fontWeight: 600, cursor: "pointer" };
const primary: React.CSSProperties = { ...btn, background: "#222", color: "white" };

export default function DeviceSetupPage() {
  const { workspaceId, currentWorkspace } = useWorkspace();
  const [members, setMembers] = useState<WorkspaceMemberPublic[]>([]);
  const [employees, setEmployees] = useState<Employee[]>([]);
  const [invites, setInvites] = useState<DeviceSetupInvitation[]>([]);
  const [capacity, setCapacity] = useState<DeviceCapacity | null>(null);
  const [memberId, setMemberId] = useState("");
  const [occupation, setOccupation] = useState("");
  const [method, setMethod] = useState<"employee" | "managed">("employee");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [recoveringInviteId, setRecoveringInviteId] = useState("");
  const [recoveryCandidates, setRecoveryCandidates] = useState<{device_uuid: string; hostname: string; status: string}[]>([]);
  const [recoveryDeviceUuid, setRecoveryDeviceUuid] = useState("");

  const load = useCallback(async () => {
    if (!workspaceId) return;
    const [m, e, i, c] = await Promise.all([
      workspaceMembersService.list(workspaceId),
      employeesService.list(workspaceId),
      deviceSetupService.list(workspaceId),
      deviceManagementService.getDeviceCapacity(workspaceId),
    ]);
    setMembers(m.members.filter(x => x.status === "active"));
    setEmployees(e.employees);
    setInvites(i.invitations);
    setCapacity(c);
  }, [workspaceId]);

  useEffect(() => { load().catch(err => setMessage(String(err?.message || err))); }, [load]);
  const selected = useMemo(() => members.find(m => m.user_id === memberId), [members, memberId]);
  const linkedEmployee = useMemo(() => employees.find(e => e.user_id === memberId), [employees, memberId]);
  useEffect(() => { setOccupation(linkedEmployee?.job_title ?? ""); }, [linkedEmployee]);

  const submit = async () => {
    if (!workspaceId || !selected || !occupation.trim()) return;
    setBusy(true); setMessage("");
    try {
      await deviceSetupService.create(workspaceId, { member_user_id: selected.user_id, job_function: occupation.trim(), installation_method: method });
      setMessage("Invitation saved. The employee can find it under My device invitations. Share that page link.");
      await load();
    } catch (err: unknown) { setMessage(err instanceof Error && err.message ? err.message : "Unable to create invitation"); }
    finally { setBusy(false); }
  };
  const act = async (id: string, action: "approve" | "revoke") => {
    if (!workspaceId) return;
    if (action === "revoke" && !window.confirm("Revoke this device setup invitation? An unused enrollment authorization will no longer be valid.")) return;
    setBusy(true); setMessage("");
    try { await deviceSetupService[action](workspaceId, id); await load(); }
    catch (err: unknown) { setMessage(err instanceof Error && err.message ? err.message : "Action failed"); }
    finally { setBusy(false); }
  };

  const reviewRecovery = async (inviteId: string) => {
    if (!workspaceId) return;
    setBusy(true); setMessage("");
    try {
      const response = await deviceSetupService.recoveryCandidates(workspaceId, inviteId);
      setRecoveringInviteId(inviteId);
      setRecoveryCandidates(response.devices);
      setRecoveryDeviceUuid("");
      if (!response.devices.length) setMessage("No eligible existing device is linked to this exact workspace user.");
    } catch (err: unknown) { setMessage(err instanceof Error && err.message ? err.message : "Unable to load recovery candidates"); }
    finally { setBusy(false); }
  };

  const authorizeRecovery = async (inviteId: string) => {
    if (!workspaceId || !recoveryDeviceUuid || busy) return;
    const picked = recoveryCandidates.find(d => d.device_uuid === recoveryDeviceUuid);
    if (!picked) return;
    if (!window.confirm(`Authorize recovery for the existing ${picked.hostname} computer for this invited employee? Existing device and license will be preserved. Only do this with the employee's consent.`)) return;
    setBusy(true); setMessage("");
    try {
      await deviceSetupService.authorizeRecovery(workspaceId, inviteId, recoveryDeviceUuid);
      setMessage(`Owner authorized existing-device credential recovery for ${picked.hostname}. Employee can now retry the issued invitation.`);
      setRecoveringInviteId(""); setRecoveryCandidates([]); setRecoveryDeviceUuid("");
      await load();
    } catch (err: unknown) { setMessage(err instanceof Error && err.message ? err.message : "Recovery authorization failed"); }
    finally { setBusy(false); }
  };

  const cancelRecovery = async (inviteId: string) => {
    if (!workspaceId || busy || !window.confirm("Cancel pending credential recovery? The previous active device credential remains valid. The employee must request a fresh approved invitation to try again.")) return;
    setBusy(true); setMessage("");
    try { await deviceSetupService.cancelRecovery(workspaceId, inviteId); setMessage("Pending recovery cancelled; previous credentials preserved."); await load(); }
    catch (err: unknown) { setMessage(err instanceof Error && err.message ? err.message : "Unable to cancel recovery"); }
    finally { setBusy(false); }
  };

  if (!workspaceId || !currentWorkspace) return <main style={{ padding: 24 }}>Select a workspace to manage device onboarding.</main>;
  return <main style={{ padding: 24, maxWidth: 1200, margin: "0 auto", display: "grid", gap: 18, color: "#17243a" }}>
    <header><Link href="/devices" style={{ color: "#65738a" }}>← Device Assignment</Link><h1 style={{ fontSize: 28, fontWeight: 750, margin: "8px 0" }}>Set up employee device</h1><p style={{ color: "#64748b" }}>Reserve an invitation for a workspace user. Enrollment consumes a license only when a real computer registers.</p></header>
    {capacity && <section style={{ display: "grid", gridTemplateColumns: "repeat(3,minmax(0,1fr))", gap: 12 }}>
      {[["Licensed", capacity.licensed_slots ?? (capacity.billing_exempt ? "Exempt" : "Not configured")],["Registered",capacity.registered_devices],["Available here", capacity.available_slots ?? (capacity.billing_exempt ? "Exempt" : "Not configured")]].map(([k,v]) =>
        <div key={k} style={panel}><div style={{ color: "#65738a" }}>{k}</div><div style={{ fontSize: 28, fontWeight: 750 }}>{v}</div></div>)}</section>}
    <section style={panel}><h2 style={{ fontSize: 20, fontWeight: 700 }}>1. Choose workspace user</h2>
      <p style={{ color: "#65738a", marginBottom: 14 }}>Only active members of this workspace can receive an invitation. An existing linked employee profile is reused.</p>
      <label htmlFor="member">Workspace member</label>
      <select id="member" value={memberId} onChange={e=>setMemberId(e.target.value)} style={field}>
        <option value="">Select an active workspace user</option>
        {members.map(m=><option key={m.user_id} value={m.user_id}>{m.username || m.email} ({m.role_key})</option>)}
      </select>
      {selected && <p style={{ color: "#65738a", marginTop: 8 }}>{linkedEmployee ? `Linked employee: ${linkedEmployee.full_name || linkedEmployee.employee_code}` : "No linked employee record. Link an employee before assigning the enrolled computer for monitoring."}</p>}
    </section>
    <section style={panel}><h2 style={{ fontSize: 20, fontWeight: 700 }}>2. Job function and installation</h2>
      <label htmlFor="job">Occupation (work classification policy hint)</label>
      <input id="job" style={field} value={occupation} onChange={e=>setOccupation(e.target.value)} placeholder="e.g. Accountant or Video Editor" maxLength={100}/>
      <p style={{ color: "#65738a", margin: "8px 0 16px" }}>This label does not itself enable activity classification. Job policy rules require a separately verified backend engine.</p>
      <label htmlFor="method">Installation method</label><select id="method" style={field} value={method} onChange={e=>setMethod(e.target.value as typeof method)}>
        <option value="employee">Employee-approved Windows installer</option><option value="managed">Company-managed Windows deployment</option>
      </select>
    </section>
    <section style={panel}><h2 style={{ fontSize: 20, fontWeight: 700 }}>3. Send device invitation</h2>
      <p style={{ color: "#65738a" }}>Employee signs in → accepts invitation → owner approves → employee requests a short-lived enrollment code → installs the approved agent → registers the computer → owner assigns the real device.</p>
      <button style={primary} disabled={!memberId || !occupation.trim() || busy || !capacity?.can_enroll} onClick={submit}>Create invitation for workspace user</button>
      {message && <p role="status" style={{ padding: 12, background: "#fff3d0", borderRadius: 8, marginTop: 12 }}>{message}</p>}
      <p style={{ marginTop: 10 }}>Employee invitation page: <Link href="/my-device-invitations" style={{ textDecoration: "underline" }}>/my-device-invitations</Link></p>
    </section>
    <section style={panel}><h2 style={{ fontSize: 20, fontWeight: 700 }}>Invitations</h2>
      <div style={{ overflowX: "auto" }}><table style={{ width: "100%", borderCollapse: "collapse", textAlign: "left" }}><thead><tr>{["Workspace user","Occupation","Status","Expires","Action"].map(x=><th key={x} style={{ padding: 10, borderBottom: "1px solid #eee" }}>{x}</th>)}</tr></thead>
      <tbody>{invites.map(i=><tr key={i.id}>
        <td style={{ padding: 10, borderBottom: "1px solid #eee" }}>{members.find(m=>m.user_id===i.member_user_id)?.username || i.member_user_id.slice(0,8)}</td>
        <td style={{ padding: 10, borderBottom: "1px solid #eee" }}>{i.job_function}</td>
        <td style={{ padding: 10, borderBottom: "1px solid #eee" }}>{i.enrolled_at ? "enrolled" : i.status}</td>
        <td style={{ padding: 10, borderBottom: "1px solid #eee" }}>{new Date(i.expires_at).toLocaleDateString()}</td>
        <td style={{ padding: 10, borderBottom: "1px solid #eee" }}>
          {i.status === "accepted" && <button style={primary} disabled={busy} onClick={()=>act(i.id,"approve")}>Approve enrollment</button>}
          {["invited","accepted","approved","code_issued"].includes(i.status) && <button style={{ ...btn, marginLeft: 5 }} disabled={busy} onClick={()=>act(i.id,"revoke")}>Revoke invitation</button>}
          {i.status === "code_issued" && <span>Code issued · check Device Activation</span>}
          {i.registered_device_uuid && i.recovery_pending_expires_at && !i.recovery_confirmed_at && !i.enrolled_at &&
            <button style={{...btn, marginLeft:5, borderColor:"#b91c1c"}} disabled={busy} onClick={()=>void cancelRecovery(i.id)}>
              Cancel pending recovery
            </button>}
          {!i.enrolled_at && !i.registered_device_uuid && ["approved","code_issued"].includes(i.status) &&
            <button style={{...btn, marginLeft:5}} disabled={busy} onClick={()=>void reviewRecovery(i.id)}>
              Review existing-device recovery
            </button>}
          {i.recovery_authorized_device_uuid && !i.enrolled_at &&
            <div style={{fontSize:12, color:"#166534", marginTop:6}}>
              Owner-authorized recovery for device {i.recovery_authorized_device_uuid.slice(0,8)}…
            </div>}
          {recoveringInviteId === i.id && <div style={{marginTop:10, display:"grid", gap:7}}>
            <label htmlFor={`recover-${i.id}`}>Choose the verified existing computer</label>
            <select id={`recover-${i.id}`} style={field} value={recoveryDeviceUuid} onChange={e=>setRecoveryDeviceUuid(e.target.value)}>
              <option value="">Select a registered device for this same employee</option>
              {recoveryCandidates.map(d=><option key={d.device_uuid} value={d.device_uuid}>{d.hostname} — {d.device_uuid.slice(0,8)} — {d.status}</option>)}
            </select>
            <button style={primary} disabled={busy || !recoveryDeviceUuid} onClick={()=>void authorizeRecovery(i.id)}>Authorize recovery of selected existing device</button>
          </div>}
        </td></tr>)}
      </tbody></table></div>
      {invites.length===0 && <p style={{ color: "#65738a" }}>No invitations yet.</p>}
    </section>
  </main>;
}
