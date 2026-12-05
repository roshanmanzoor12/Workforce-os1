"use client";

import { useEffect, useState } from "react";
import {
  deviceManagementService,
  type DeviceCapacity,
} from "@/services/device-management.service";

/** Add to the authorized Device Management view; no write privileges implied. */
export function DeviceCapacityPanel({ workspaceId }: { workspaceId: string }) {
  const [capacity, setCapacity] = useState<DeviceCapacity | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    setCapacity(null);
    setError("");
    if (!workspaceId) return;
    deviceManagementService.getDeviceCapacity(workspaceId).then(
      result => { if (!cancelled) setCapacity(result); },
      cause => { if (!cancelled) setError(cause instanceof Error ? cause.message : "Unable to load device allowance"); },
    );
    return () => { cancelled = true; };
  }, [workspaceId]);

  if (!workspaceId) return null;
  if (error) return <p role="alert">Device allowance unavailable: {error}</p>;
  if (!capacity) return <p>Loading device allowance…</p>;
  const unlimited = capacity.billing_exempt;
  return (
    <section aria-label="Device capacity" className="panel" style={{ padding: 16 }}>
      <h2>Device licenses</h2>
      <p>Plan: {capacity.plan_code} · Subscription: {capacity.subscription_status}</p>
      <dl style={{ display: "flex", flexWrap: "wrap", gap: 32 }}>
        <div><dt>Licensed</dt><dd>{unlimited ? "Exempt" : capacity.licensed_slots ?? "Not configured"}</dd></div>
        <div><dt>Registered</dt><dd>{capacity.registered_devices}</dd></div>
        <div><dt>Available here</dt><dd>{unlimited ? "Exempt" : capacity.available_slots ?? "—"}</dd></div>
      </dl>
      {capacity.allocation_enabled && <p>Workspace allocation: {capacity.workspace_registered_devices} / {capacity.workspace_allocated_slots} devices. Account availability: {capacity.account_available_slots ?? "Not configured"}.</p>}
      {!capacity.can_enroll && <p>New device enrollment is unavailable for this subscription.</p>}
      <p>Each new physical computer requires its own enrollment. Assignment does not consume another slot.</p>
    </section>
  );
}
