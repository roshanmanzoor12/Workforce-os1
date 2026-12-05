"use client";

import { useEffect, useRef, useState } from "react";
import { deviceSetupService } from "@/services/device-setup.service";

const BRIDGE = "http://127.0.0.1:43891";
const configuredUrl = process.env.NEXT_PUBLIC_WORKFORCEOS_AGENT_INSTALLER_URL ?? "";
const installerUrl = configuredUrl.startsWith("https://") ? configuredUrl : "";
const delay = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));
type Health = { ready?: boolean; nonce?: string };
type PairResponse = { enrolled?: boolean; agent_started?: boolean; error?: string; error_code?: string };
type Phase = "idle" | "waiting" | "pairing" | "done";

/** The browser does not receive a reusable credential. Server retries are
 * authenticated, explicit, limited and revoke any previous UNUSED code.
 * Origin+nonce are only a localhost pilot boundary, not production security.
 */
export function OneClickPairButton({
  workspaceId, inviteId, issued = false, recoveryAuthorized = false,
  pendingConfirmation = false, retryCount = 0,
}: { workspaceId: string; inviteId: string; issued?: boolean;
     recoveryAuthorized?: boolean; pendingConfirmation?: boolean; retryCount?: number }) {
  const [phase, setPhase] = useState<Phase>("idle");
  const [error, setError] = useState("");
  const [errorCode, setErrorCode] = useState("");
  const [alreadyInstalled, setAlreadyInstalled] = useState(false);
  const [needsRetry, setNeedsRetry] = useState(issued);
  const retriesExhausted = needsRetry && retryCount >= 3 && !pendingConfirmation;
  const mounted = useRef(true);
  const busy = useRef(false);
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  useEffect(() => { if (issued) setNeedsRetry(true); }, [issued]);

  async function health(): Promise<Health | null> {
    try {
      const res = await fetch(`${BRIDGE}/health`, { cache: "no-store", signal: AbortSignal.timeout(2500) });
      if (!res.ok) return null;
      const data = await res.json() as Health;
      return data.ready && typeof data.nonce === "string" && data.nonce.length >= 32 ? data : null;
    } catch { return null; }
  }
  useEffect(() => { void health().then(v => { if (mounted.current) setAlreadyInstalled(!!v); }); }, []);

  async function getOneUseCode(): Promise<string> {
    // If a previous attempt issued a code, never attempt the normal issue-code
    // endpoint again: it correctly rejects code_issued invitations with 409.
    if (needsRetry) {
      if (retryCount >= 3) throw new Error("Retry limit reached. Ask the workspace owner for a new approved invitation; do not reset the device identity.");
      if (!window.confirm("Retry enrollment? This invalidates the previous UNUSED enrollment code. Do not retry while another enrollment is running.")) {
        throw new Error("Retry cancelled. No code was changed.");
      }
      const retry = await deviceSetupService.retryCode(workspaceId, inviteId);
      return retry.activation_code;
    }
    try {
      const issuedCode = await deviceSetupService.issueCode(workspaceId, inviteId);
      setNeedsRetry(true);
      return issuedCode.activation_code;
    } catch (cause) {
      // Handle stale approved UI after an earlier attempt transitioned to code_issued.
      const current = await deviceSetupService.listMine(workspaceId).catch(() => null);
      const currentInvitation = current?.invitations.find(x => x.id === inviteId);
      if (currentInvitation?.status === "code_issued" && !currentInvitation.enrolled_at) {
        setNeedsRetry(true);
        throw new Error("This invitation already has an unused enrollment attempt. Select Retry enrollment to request a replacement code.");
      }
      throw cause;
    }
  }

  async function finishEnrollment() {
    if (busy.current) return;
    if (retriesExhausted) {
      setError("This invitation has used its three permitted retries. Contact the workspace owner for a fresh approved invitation.");
      return;
    }
    busy.current = true; setError(""); setErrorCode(""); setPhase("waiting");
    try {
      const until = Date.now() + 5 * 60_000;
      let bridge: Health | null = null;
      while (mounted.current && Date.now() < until) {
        bridge = await health(); if (bridge) break; await delay(1800);
      }
      if (!mounted.current) return;
      if (!bridge?.nonce) throw new Error("The approved Windows Agent was not detected. Install it and retry.");
      setAlreadyInstalled(true); setPhase("pairing");
      const activation_code = pendingConfirmation ? null : await getOneUseCode();
      const result = await fetch(`${BRIDGE}/${pendingConfirmation ? "resume-recovery" : "enroll"}`, {
        method: "POST", cache: "no-store",
        headers: pendingConfirmation
          ? { "X-WorkforceOS-Nonce": bridge.nonce }
          : { "Content-Type": "application/json", "X-WorkforceOS-Nonce": bridge.nonce },
        ...(pendingConfirmation ? {} : { body: JSON.stringify({ activation_code }) }),
        signal: AbortSignal.timeout(90_000),
      });
      const body = await result.json() as PairResponse;
      if (!result.ok || !body.enrolled) {
        if (mounted.current) setErrorCode(body.error_code ?? "");
        throw new Error(body.error || `Local enrollment failed (HTTP ${result.status}).`);
      }
      if (mounted.current) setPhase("done");
    } catch (e) {
      if (mounted.current) {
        setError(e instanceof Error ? e.message : "Device enrollment failed."); setPhase("idle");
      }
    } finally { busy.current = false; }
  }
  return <div style={{ display: "grid", gap: 9, marginTop: 12 }}>
    {phase === "idle" && errorCode === "DEVICE_ALREADY_REGISTERED" && !recoveryAuthorized &&
      <p role="alert" style={{ color: "#b91c1c" }}>This physical computer is already registered. An authorized owner must review its existing device and employee assignment before re-enrollment. Do not reset its identity.</p>}
    {phase === "idle" && (errorCode !== "DEVICE_ALREADY_REGISTERED" || recoveryAuthorized) && (
      retriesExhausted ? <p role="alert" style={{ color: "#92400e" }}>Retry limit reached (3/3). The owner must revoke the unused invitation and create a new approved invitation before another enrollment attempt. Do not reset this PC identity.</p> :
      alreadyInstalled ? <button type="button" onClick={() => void finishEnrollment()} style={primary}>
        {pendingConfirmation ? "Finish pending recovery confirmation" :
          needsRetry ? "Retry enrollment (replace unused code)" :
          recoveryAuthorized ? "Recover authorized existing PC" : "Finish installation & enroll this PC"}
      </button>
      : installerUrl ? <><a style={{ ...primary, textDecoration: "none", textAlign: "center" }} href={installerUrl} onClick={() => { void finishEnrollment(); }}>Download & Install Workforce OS</a>
          <small>Review and approve the installer in Windows. Pairing starts only once it is installed.</small></>
      : <p role="alert" style={{ color: "#92400e" }}>An approved installer URL is not configured. Contact your workspace administrator.</p>
    )}
    {phase === "waiting" && <p role="status">Waiting for the Windows Agent bridge. Approve installation if Windows prompts you.</p>}
    {phase === "pairing" && <p role="status">Registering this PC. Please do not retry while the request is running.</p>}
    {phase === "done" && <p role="status" style={{ color: "#166534" }}>Windows Agent enrolled. Verify the installed Agent&apos;s status and the employee-device link in the owner dashboard.</p>}
    {error && <p role="alert" style={{ color: "#b91c1c" }}>{error}</p>}
  </div>;
}
const primary: React.CSSProperties = { background: "#1b2737", color: "white", border: 0, padding: "11px 14px", borderRadius: 9, fontWeight: 650, cursor: "pointer" };
