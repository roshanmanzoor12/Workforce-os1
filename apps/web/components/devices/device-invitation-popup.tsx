"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { OneClickPairButton } from "@/components/devices/OneClickPairButton";
import { useWorkspace } from "@/contexts/workspace-context";
import { deviceSetupService, type DeviceSetupInvitation } from "@/services/device-setup.service";

const surface: React.CSSProperties = { background: "#fffdf9", color: "#17243a", border: "1px solid #ddd8cd", borderRadius: 14, padding: 22, maxWidth: 560, width: "calc(100% - 32px)", maxHeight: "85vh", overflowY: "auto", boxShadow: "0 24px 90px #17243a4d" };
const primary: React.CSSProperties = { background: "#202020", color: "white", border: 0, borderRadius: 8, padding: "11px 17px", fontWeight: 600, cursor: "pointer" };
const secondary: React.CSSProperties = { background: "white", color: "#17243a", border: "1px solid #ddd8cd", borderRadius: 8, padding: "11px 17px", fontWeight: 600, cursor: "pointer" };

/** Invitation approval does not enroll a physical PC or activate tracking. */
export function DeviceInvitationPopup() {
  const { workspaceId, user } = useWorkspace();
  const [invites, setInvites] = useState<DeviceSetupInvitation[]>([]);
  const [dismissed, setDismissed] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [code, setCode] = useState("");
  const [codeInviteId, setCodeInviteId] = useState("");

  const refresh = useCallback(async () => {
    if (!workspaceId || !user?.id) { setInvites([]); return; }
    try {
      const result = await deviceSetupService.listMine(workspaceId);
      setInvites(result.invitations);
    } catch {
      // Do not disrupt pages while authorization or backend is unavailable.
      setInvites([]);
    }
  }, [workspaceId, user?.id]);

  useEffect(() => {
    setDismissed([]);
    setError("");
    setCode("");
    setCodeInviteId("");
    void refresh();
    const id = window.setInterval(() => { void refresh(); }, 60000);
    return () => window.clearInterval(id);
  }, [refresh]);

  const ownInvites = invites.filter(i => i.member_user_id === user?.id);
  const invitation = ownInvites.find(i => i.id === codeInviteId && Boolean(code)) ?? ownInvites.find(i =>
    (i.status === "invited" || i.status === "approved") &&
    !dismissed.includes(i.id)
  );
  if (!invitation || !workspaceId || !user?.id) return null;

  async function action(kind: "accept" | "issueCode") {
    if (!invitation || !workspaceId) return;
    setBusy(true); setError("");
    try {
      if (kind === "accept") {
        await deviceSetupService.accept(workspaceId, invitation.id);
        setDismissed(old => [...old, invitation.id]);
      } else {
        const result = await deviceSetupService.issueCode(workspaceId, invitation.id);
        setCode(result.activation_code); // Memory only; never log or persist.
        setCodeInviteId(invitation.id);
      }
      await refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Invitation action failed");
    } finally {
      setBusy(false);
    }
  }

  return <div role="presentation" style={{ position: "fixed", inset: 0, zIndex: 1100, background: "#10182799", display: "flex", alignItems: "center", justifyContent: "center", padding: 12 }}>
    <section role="dialog" aria-modal="true" aria-labelledby="device-invite-title" style={surface}>
      <div style={{ display: "flex", justifyContent: "space-between", gap: 16 }}>
        <div><div style={{ fontSize: 12, color: "#846408", fontWeight: 700 }}>WORKFORCE OS · DEVICE ONBOARDING</div>
          <h2 id="device-invite-title" style={{ fontSize: 23, fontWeight: 750, margin: "8px 0" }}>Install Workforce OS Agent</h2>
        </div>
        <button type="button" style={secondary} onClick={() => { setDismissed(x => [...x, invitation.id]); setCode(""); setCodeInviteId(""); }}>Not now</button>
      </div>
      <p>Your workspace administrator has invited you to register a Windows computer for your work account.</p>
      <p><strong>Occupation:</strong> {invitation.job_function}</p>
      <p><strong>Invitation status:</strong> {invitation.status === "invited" ? "Awaiting your acceptance" : "Approved by administrator"}</p>
      <p><strong>Expires:</strong> {new Date(invitation.expires_at).toLocaleString()}</p>
      <div style={{ padding: 12, borderRadius: 8, background: "#f6f2e9", fontSize: 13, lineHeight: 1.6, marginBottom: 16 }}>
        Read your workplace monitoring disclosure before installing. The installer must be approved by you (or deployed by authorized IT). The agent may report permitted activity, applications, websites and optional screenshots according to policy. Live screen sharing has a separate authorization flow.
      </div>
      {error && <p role="alert" style={{ color: "#b91c1c" }}>{error}</p>}
      {code ? <div style={{ display: "grid", gap: 8 }}>
        <p><strong>Single-use enrollment code</strong> — use it on this Windows PC in the approved Agent enrollment flow. Shown only once; do not share.</p>
        <input aria-label="Enrollment code" value={code} readOnly style={{ width: "100%", padding: 12, border: "1px solid #ddd", borderRadius: 8 }}/>
        <button type="button" style={secondary} onClick={() => { void navigator.clipboard.writeText(code).catch(() => setError("Copy failed. Copy the code manually.")); }}>Copy code</button>
        <p style={{ fontSize: 13 }}>Installation is a separate step: an approved, signed Workforce OS installer must be supplied by your administrator. This popup does not download or install executable software.</p>
      </div> : <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
        {invitation.status === "invited" && <button type="button" disabled={busy} style={primary} onClick={() => void action("accept")}>{busy ? "Processing..." : "Accept invitation"}</button>}
        {/* WORKFORCEOS_RETRY_BUTTON_V1 */}{(invitation.status === "approved" || invitation.status === "code_issued") && <div style={{ display: "grid", gap: 8, width: "100%" }}>
          <p style={{ fontSize: 13, margin: 0 }}>Install the official signed Workforce OS Agent on this PC first, then connect it without entering a code.</p>
          <OneClickPairButton workspaceId={workspaceId} inviteId={invitation.id} issued={invitation.status === "code_issued"} />
        </div>}
        <Link href="/my-device-invitations" style={{ ...secondary, textDecoration: "none" }} onClick={() => setDismissed(x => [...x, invitation.id])}>View all invitations</Link>
      </div>}
    </section>
  </div>;
}
