"use client";
import Link from "next/link";
import { Activity, ArrowUpRight } from "lucide-react";
import { useWorkspace } from "@/contexts/workspace-context";
import { eligibleRow, healthHref } from "./health-selection";
import type { Device } from "@/services/devices.service";

export function DeviceHealthLink({workspaceId,device}:{workspaceId:string|null;device:Device}) {
  const context=useWorkspace();
  if (!eligibleRow(device)) return <span className="text-muted">Not applicable</span>;
  const href=workspaceId && workspaceId===context.workspaceId ? healthHref(workspaceId,device.id) : null;
  // All-device health is currently owner-only in the backend. Never advertise team-wide access.
  const allowed=context.membership?.role_key?.toLowerCase()==="owner" && context.effectivePermissions.includes("devices.all.read") && context.effectivePermissions.includes("monitoring.all.read");
  if (!href || !allowed) return <span className="text-muted">Access restricted</span>;
  return <Link href={href} prefetch={false} className="button button--outline button--sm" aria-label={`View component health for ${device.hostname}`}><Activity size={14} aria-hidden="true"/>View health<ArrowUpRight size={13} aria-hidden="true"/></Link>;
}
