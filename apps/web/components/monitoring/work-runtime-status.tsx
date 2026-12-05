"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api/client";
import { getAuthSession } from "@/lib/auth/session";

type WorkStatus = {
  state: string;
  assigned_device: string | null;
  device_online: boolean;
  work_authorized: boolean;
  physical_device_verified: boolean;
  native_enrollment_confirmed: boolean;
  checked_at: string;
};
const descriptions: Record<string, string> = {
  no_employee_profile: "No active employee profile",
  employee_inactive: "Employee is inactive",
  consent_required: "Monitoring permission not granted",
  no_assigned_device: "No assigned computer",
  device_assignment_ambiguous: "Multiple assigned computers — administrator review required",
  device_offline: "Assigned computer is offline or heartbeat is stale",
  waiting_for_work_lease: "Waiting for server work authorization",
  work_authorized: "Server work authorization active",
};

export function WorkRuntimeStatus({ workspaceId, userId }: { workspaceId: string; userId: string }) {
  const [status, setStatus] = useState<WorkStatus | null>(null);
  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const tick = async () => {
      const auth = getAuthSession();
      if (cancelled || auth?.user?.id !== userId || !auth.accessToken) {
        if (!cancelled) setStatus(null);
        return;
      }
      try {
        const data = await api.get<WorkStatus>(`/workspaces/${workspaceId}/agent-runtime/my-status`,
          { token: auth.accessToken, retryOnUnauthorized: false });
        if (!cancelled && getAuthSession()?.user?.id === userId && typeof data.work_authorized === "boolean") setStatus(data);
      } catch {
        if (!cancelled) setStatus(null);
      } finally {
        if (!cancelled) timer = setTimeout(() => void tick(), 10000);
      }
    };
    void tick();
    return () => { cancelled = true; if (timer !== undefined) clearTimeout(timer); };
  }, [workspaceId, userId]);
  return <div role="status" aria-live="polite" style={{ padding: 12, border: "1px solid #dcdedc", borderRadius: 10, marginBottom: 12 }}>
    <strong>Current work status</strong>
    <div>{status ? descriptions[status.state] ?? "Unknown server status" : "Checking status / status unavailable"}</div>
    {status?.assigned_device && <div>Assigned computer: {status.assigned_device}</div>}
    {status && <div>Device heartbeat: {status.device_online ? "Recent" : "Not confirmed"}</div>}
    {status && <div>Current browser login lease: {status.work_authorized ? "Authorized" : "Not active"}</div>}
    {status && <div>Native enrollment confirmation: {status.native_enrollment_confirmed ? "Confirmed for current lease" : "Not confirmed"}</div>}
    <small>Device credential confirmation is not hardware attestation or proof of continuous Windows user presence. Use End work or revoke permission. Screen sharing requires separate approval.</small>
  </div>;
}
