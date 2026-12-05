"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { deviceSetupService, type DeviceSetupInvitation } from "@/services/device-setup.service";
import { workspaceMembersService } from "@/services/workspace-members.service";
import { employeesService } from "@/services/employees.service";

type Member = { user_id: string; username?: string | null; email?: string | null };
type EmployeeLink = { user_id?: string | null };

const border = "1px solid #e7e4dc";
const muted = "#64748b";
const labels: Record<string, string> = {
  invited: "Invitation sent",
  accepted: "Waiting for owner approval",
  approved: "Approved — awaiting enrollment code",
  code_issued: "Enrollment code issued — awaiting real computer",
  revoked: "Revoked",
};

/** Owner-only panel; must be mounted only in an existing authorized owner/admin view.
 * Invitation != installed device. Do not assign a license to fictitious placeholders.
 */
export function DeviceOnboardingStatus({ workspaceId }: { workspaceId: string }) {
  const [invites, setInvites] = useState<DeviceSetupInvitation[]>([]);
  const [members, setMembers] = useState<Member[]>([]);
  const [linked, setLinked] = useState<Set<string>>(new Set());
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState("");
  const [revision, setRevision] = useState(0);

  const refresh = useCallback(async () => {
    if (!workspaceId) return;
    const [invitationData, memberData, employeeData] = await Promise.all([
      deviceSetupService.list(workspaceId),
      workspaceMembersService.list(workspaceId),
      employeesService.list(workspaceId),
    ]);
    setInvites(invitationData.invitations);
    setMembers(memberData.members);
    setLinked(new Set(employeeData.employees.map((e: EmployeeLink) => e.user_id).filter((id): id is string => Boolean(id))));
  }, [workspaceId]);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError("");
    if (!workspaceId) { setInvites([]); setLoading(false); return; }
    // Results are ignored on workspace changes; no unsafe cross-workspace display.
    const load = async () => {
      try {
        const [invitationData, memberData, employeeData] = await Promise.all([
          deviceSetupService.list(workspaceId),
          workspaceMembersService.list(workspaceId),
          employeesService.list(workspaceId),
        ]);
        if (cancelled) return;
        setInvites(invitationData.invitations);
        setMembers(memberData.members);
        setLinked(new Set(employeeData.employees.map((e: EmployeeLink) => e.user_id).filter((id): id is string => Boolean(id))));
      } catch (cause) {
        if (!cancelled) setError(cause instanceof Error ? cause.message : "Unable to load onboarding requests");
      } finally { if (!cancelled) setLoading(false); }
    };
    void load();
    return () => { cancelled = true; };
  }, [workspaceId, revision]);

  const active = useMemo(() => invites.filter(i => i.status !== "revoked"), [invites]);
  const pending = active.filter(i => i.status === "invited" || i.status === "accepted");
  const name = (id: string) => {
    const member = members.find(m => m.user_id === id);
    return member?.username || member?.email || `Member ${id.slice(0, 8)}`;
  };
  const approve = async (id: string) => {
    if (!workspaceId || busyId) return;
    setBusyId(id);
    setError("");
    try {
      await deviceSetupService.approve(workspaceId, id);
      await refresh();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Approval failed");
    } finally { setBusyId(""); }
  };

  if (!workspaceId) return null;
  return <section aria-label="Employee device onboarding" style={{ border, borderRadius: 12, background: "#fffdf9", padding: 16, margin: "16px 0", color: "#162238" }}>
    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "start", gap: 12, flexWrap: "wrap" }}>
      <div>
        <h3 style={{ fontWeight: 750, fontSize: 16, margin: 0 }}>Employee device onboarding</h3>
        <p style={{ color: muted, fontSize: 12, margin: "5px 0" }}>Invitations are setup requests, not enrolled devices. Only real computers appear in the assignment inventory.</p>
      </div>
      <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
        <span style={{ fontSize: 12, color: muted }}>{pending.length} awaiting action</span>
        <button type="button" onClick={() => setRevision(n => n + 1)} style={{ border, borderRadius: 7, background: "white", padding: "7px 10px", cursor: "pointer" }}>Refresh</button>
        <Link href="/devices/setup" style={{ background: "#232323", color: "white", borderRadius: 7, padding: "8px 12px", fontSize: 12, textDecoration: "none" }}>Assign user &amp; invite</Link>
      </div>
    </div>
    {error && <p role="alert" style={{ color: "#b91c1c", fontSize: 12 }}>{error}</p>}
    {loading && <p role="status" style={{ fontSize: 12, color: muted }}>Loading onboarding status…</p>}
    {!loading && !active.length && <p style={{ fontSize: 12, color: muted, marginTop: 12 }}>No active invitations. Choose a workspace user to start the first computer setup.</p>}
    {!loading && active.length > 0 && <div style={{ overflowX: "auto", marginTop: 12 }}>
      <table style={{ width: "100%", borderCollapse: "collapse", minWidth: 620, fontSize: 12, textAlign: "left" }}>
        <thead><tr style={{ background: "#f7f5f1" }}>{["Workspace user", "Occupation", "Onboarding status", "Employee link", "Action"].map(h => <th key={h} style={{ padding: "10px 12px", borderBottom: border }}>{h}</th>)}</tr></thead>
        <tbody>{active.map(i => <tr key={i.id} style={{ borderBottom: border }}>
          <td style={{ padding: "11px 12px", fontWeight: 650 }}>{name(i.member_user_id)}</td>
          <td style={{ padding: "11px 12px" }}>{i.job_function}</td>
          <td style={{ padding: "11px 12px" }}>{labels[i.status] || i.status}</td>
          <td style={{ padding: "11px 12px" }}>{linked.has(i.member_user_id) ? <span style={{ color: "#166534" }}>Linked</span> : <span style={{ color: "#a16207" }}>Employee link required</span>}</td>
          <td style={{ padding: "11px 12px" }}>{i.status === "accepted" ? <button type="button" disabled={Boolean(busyId)} onClick={() => void approve(i.id)} style={{ padding: "7px 10px", background: "#202020", border: 0, borderRadius: 7, color: "white", cursor: "pointer" }}>{busyId === i.id ? "Approving…" : "Approve invite"}</button> : <Link href="/devices/setup" style={{ textDecoration: "underline" }}>View details</Link>}</td>
        </tr>)}</tbody>
      </table>
    </div>}
    <p style={{ fontSize: 11, color: muted, margin: "11px 0 0" }}>Approval permits the invitation flow; it does not install software, approve a physical computer, or activate tracking. Enrollment and employee linkage must be verified separately.</p>
  </section>;
}
