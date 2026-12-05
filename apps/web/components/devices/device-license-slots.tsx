"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { DeviceHealthLink } from "./device-health-link";
import { DeviceOnboardingStatus } from "@/components/devices/device-onboarding-status";
import { Laptop2, RefreshCw, Plus, CircleDashed, ShieldAlert } from "lucide-react";
import { deviceManagementService, type DeviceCapacity } from "@/services/device-management.service";
import { devicesService, type Device } from "@/services/devices.service";

const PAGE_SIZE = 10;
const PLAN_LABELS: Record<string, string> = {
  starter: "Starter", professional: "Plus", business: "Advanced", free: "Free",
};
const border = "1px solid #e7e4dc";
const muted = "#64748b";
const ink = "#162238";

type SlotRow = { kind: "device"; device: Device; key: string } | { kind: "available"; number: number; key: string };

function readableDate(date: string | null): string {
  if (!date) return "Never";
  const value = new Date(date);
  return Number.isNaN(value.getTime()) ? "Unknown" : value.toLocaleDateString();
}

function Metric({ title, value, caption }: { title: string; value: string | number; caption: string }) {
  return (
    <div style={{ border, borderRadius: 12, padding: 16, background: "#fffdfa", minWidth: 0 }}>
      <div style={{ fontSize: 12, fontWeight: 600, color: muted }}>{title}</div>
      <div style={{ fontSize: 30, fontWeight: 750, color: ink, marginTop: 5, fontVariantNumeric: "tabular-nums" }}>{value}</div>
      <div style={{ fontSize: 11, color: muted, marginTop: 5 }}>{caption}</div>
    </div>
  );
}

/**
 * Read-only, owner-gated UI. An empty license is NOT a device and cannot be
 * assigned or monitored until the real Windows agent has enrolled.
 * Existing device assignment, agent, and screen-companion code is untouched.
 */
export function DeviceLicenseSlots({ workspaceId }: { workspaceId: string }) {
  const [capacity, setCapacity] = useState<DeviceCapacity | null>(null);
  const [devices, setDevices] = useState<Device[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [page, setPage] = useState(0);
  const [reload, setReload] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError("");
    setPage(0);
    setCapacity(null);
    setDevices([]);
    if (!workspaceId) {
      setLoading(false);
      return;
    }
    Promise.all([
      deviceManagementService.getDeviceCapacity(workspaceId),
      devicesService.list(workspaceId, { includeInactive: true }),
    ]).then(([nextCapacity, response]) => {
      if (cancelled) return;
      setCapacity(nextCapacity);
      setDevices(response.devices);
    }).catch((reason: unknown) => {
      if (!cancelled) setError(reason instanceof Error ? reason.message : "Unable to load device licenses");
    }).finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [workspaceId, reload]);

  const activeDevices = useMemo(() => devices.filter(d => d.status !== "revoked"), [devices]);
  const billingUsed = capacity?.registered_devices ?? 0;
  const licensed = capacity?.licensed_slots ?? null;
  // For exempt accounts, the API deliberately returns null for numeric capacity.
  // Never label invented values as a purchased entitlement.
  const remaining = capacity?.available_slots ?? null;
  const rows = useMemo<SlotRow[]>(() => {
    if (!capacity) return [];
    const enrolled: SlotRow[] = activeDevices.map(device => ({ kind: "device", device, key: `device:${device.id}` }));
    // Device records in this workspace are shown first. Remaining slots are
    // account-level opportunities, NOT identifiers reserved for specific PCs.
    const emptyCount = remaining ?? 0;
    const placeholders: SlotRow[] = Array.from({ length: Math.min(emptyCount, 1000) }, (_, index) => ({
      kind: "available", number: index + 1, key: `empty:${index + 1}`,
    }));
    return [...enrolled, ...placeholders];
  }, [capacity, activeDevices, remaining]);
  const pageCount = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
  const currentPage = Math.min(page, pageCount - 1);
  const visible = rows.slice(currentPage * PAGE_SIZE, (currentPage + 1) * PAGE_SIZE);

  if (!workspaceId) return null;
  return (
    <section aria-label="Device license slots" style={{ border, borderRadius: 14, padding: 20, background: "#fff", marginBottom: 20, color: ink, boxShadow: "0 1px 2px rgba(15,23,42,.04)" }}>
      <div style={{ display: "flex", alignItems: "start", justifyContent: "space-between", gap: 16, flexWrap: "wrap" }}>
        <div>
          <h2 style={{ fontWeight: 750, fontSize: 20, margin: 0 }}>Device licenses &amp; computer setup</h2>
          <p style={{ fontSize: 13, color: muted, margin: "5px 0 0" }}>Enroll a Windows computer to use a license, then assign the real device to an employee below.</p>
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <button type="button" onClick={() => setReload(v => v + 1)} style={{ display: "inline-flex", alignItems: "center", gap: 6, border, borderRadius: 8, padding: "9px 13px", background: "white", fontSize: 12, cursor: "pointer" }}><RefreshCw size={14} /> Refresh</button>
          <Link href="/devices/setup" style={{ display: "inline-flex", alignItems: "center", gap: 6, borderRadius: 8, padding: "9px 13px", background: "#252522", color: "white", textDecoration: "none", fontWeight: 600, fontSize: 12 }}><Plus size={14} /> Set up computer</Link>
        </div>
      </div>

      {error && <div role="alert" style={{ marginTop: 14, color: "#b91c1c", fontSize: 13 }}>Device licenses unavailable: {error}</div>}
      {loading && <p role="status" style={{ color: muted, marginTop: 16 }}>Loading device licenses…</p>}
      {!loading && capacity && !error && (
        <>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(165px,1fr))", gap: 12, marginTop: 18 }}>
            <Metric title="Purchased plan" value={PLAN_LABELS[capacity.plan_code] ?? capacity.plan_code} caption={`Subscription: ${capacity.subscription_status}`} />
            <Metric title="Licensed computers" value={licensed === null ? (capacity.billing_exempt ? "Exempt" : "Not configured") : licensed} caption="Across the billing account" />
            <Metric title="Billable devices used" value={billingUsed} caption="Across the billing account" />
            <Metric title="Available in this workspace" value={remaining === null ? (capacity.billing_exempt ? "Exempt" : "Not configured") : remaining} caption={capacity.can_enroll ? "Ready for enrollment" : "Enrollment unavailable"} />
          </div>
          {capacity.billing_exempt && <p style={{ display: "flex", alignItems: "center", gap: 7, background: "#fffbeb", color: "#92400e", borderRadius: 8, padding: 10, fontSize: 12, marginTop: 12 }}><ShieldAlert size={15} /> Billing exemption is active. Numeric plan limits are not enforced for this account.</p>}
          {capacity.allocation_enabled && <p style={{ color: muted, marginTop: 12 }}>Workspace allocation: {capacity.workspace_registered_devices} / {capacity.workspace_allocated_slots}. Account available: {capacity.account_available_slots ?? "Not configured"}.</p>}
          <DeviceOnboardingStatus workspaceId={workspaceId} />
          <div style={{ display: "flex", justifyContent: "space-between", gap: 10, flexWrap: "wrap", marginTop: 20, marginBottom: 12 }}>
            <div>
              <h3 style={{ fontSize: 15, fontWeight: 700, margin: 0 }}>Enrolled computers &amp; available license slots</h3>
              <p style={{ color: muted, fontSize: 12, margin: "4px 0 0" }}>{activeDevices.length} non-revoked registrations in this workspace. Availability respects the account limit and any published workspace allocation.</p>
            </div>
            <span style={{ color: muted, fontSize: 12 }}>Showing {rows.length ? currentPage * PAGE_SIZE + 1 : 0}–{Math.min(rows.length, (currentPage + 1) * PAGE_SIZE)} of {rows.length}</span>
          </div>
          <div style={{ border, borderRadius: 12, overflowX: "auto" }}>
            <table style={{ width: "100%", minWidth: 960, borderCollapse: "collapse", textAlign: "left", fontSize: 12 }}>
              <thead><tr style={{ background: "#f7f5f1", color: "#526075" }}>
                {['Computer / license', 'Employee', 'Registration', 'Last seen', 'Component health', 'Action'].map(label => <th key={label} scope="col" style={{ padding: "12px 14px", fontWeight: 600, borderBottom: border }}>{label}</th>)}
              </tr></thead>
              <tbody>
                {visible.map(row => {
                  if (row.kind === "device") {
                    const device = row.device;
                    return <tr key={row.key} style={{ borderBottom: border }}>
                      <td style={{ padding: "11px 14px" }}><div style={{ display: "flex", alignItems: "center", gap: 10 }}><span style={{ background: "#f1f4f7", borderRadius: 7, padding: 8 }}><Laptop2 size={16} /></span><div><strong style={{ fontSize: 12 }}>{device.hostname}</strong><div style={{ color: muted, marginTop: 3 }}>{device.os_name}{device.os_version ? ` · ${device.os_version}` : ""}</div></div></div></td>
                      <td style={{ padding: "11px 14px" }}>{device.employee_id ? <span style={{ color: "#166534" }}>Assigned</span> : <span style={{ background: "#fef3c7", padding: "5px 8px", borderRadius: 6 }}>Not assigned</span>}</td>
                      <td style={{ padding: "11px 14px" }}><span className={`badge ${device.status === "active" && device.is_active ? "badge--success" : "badge--neutral"}`}>{device.status === "active" && device.is_active ? "Registered · active" : device.status}</span></td>
                      <td style={{ padding: "11px 14px", color: muted }}>{readableDate(device.last_seen_at)}</td>
                      <td style={{ padding: "11px 14px" }}><DeviceHealthLink workspaceId={workspaceId} device={device} /></td>
                      <td style={{ padding: "11px 14px", color: muted }}>Select in assignment table below</td>
                    </tr>;
                  }
                  return <tr key={row.key} style={{ borderBottom: border, background: "#fffefa" }}>
                    <td style={{ padding: "11px 14px" }}><div style={{ display: "flex", alignItems: "center", gap: 10 }}><span style={{ background: "#fff1c9", borderRadius: 7, padding: 8 }}><Laptop2 size={16} /></span><div><strong>License slot {String(row.number).padStart(2, "0")}</strong><div style={{ color: muted, marginTop: 3 }}>No computer enrolled yet</div></div></div></td>
                    <td style={{ padding: "11px 14px", color: muted }}>—</td>
                    <td style={{ padding: "11px 14px" }}><span style={{ background: "#fef3c7", color: "#92400e", borderRadius: 16, padding: "5px 9px" }}><CircleDashed size={12} style={{ display: "inline", verticalAlign: "middle", marginRight: 4 }} />Available</span></td>
                    <td style={{ padding: "11px 14px", color: muted }}>Never</td>
                    <td style={{ padding: "11px 14px", color: muted }}>Not enrolled</td>
                    <td style={{ padding: "11px 14px" }}><Link href="/devices/setup" style={{ display: "inline-block", textDecoration: "none", padding: "7px 11px", border, borderRadius: 7, color: ink, fontWeight: 600 }}>Set up computer →</Link></td>
                  </tr>;
                })}
                {!visible.length && <tr><td colSpan={6} style={{ padding: 26, textAlign: "center", color: muted }}>No enrolled computers or numeric available licenses to display.</td></tr>}
              </tbody>
            </table>
          </div>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10, marginTop: 13 }}>
            <p style={{ margin: 0, color: muted, fontSize: 11 }}>Empty slots are license opportunities, not installed agents. Registration status is not online status. Open Component health for the latest authorized evidence.</p>
            <div style={{ display: "flex", alignItems: "center", gap: 9 }}>
              <button type="button" disabled={currentPage === 0} onClick={() => setPage(v => Math.max(0, v - 1))} style={{ border, borderRadius: 7, padding: "6px 10px", background: "white", cursor: "pointer" }}>Previous</button>
              <span style={{ color: muted, fontSize: 12 }}>{currentPage + 1} / {pageCount}</span>
              <button type="button" disabled={currentPage >= pageCount - 1} onClick={() => setPage(v => Math.min(pageCount - 1, v + 1))} style={{ border, borderRadius: 7, padding: "6px 10px", background: "white", cursor: "pointer" }}>Next</button>
            </div>
          </div>
        </>
      )}
    </section>
  );
}
