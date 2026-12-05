import { api } from "@/lib/api/client";

export type DeviceSetupInvitation = {
  id: string;
  workspace_id: string;
  member_user_id: string;
  job_function: string;
  installation_method: "employee" | "managed";
  status: "invited" | "accepted" | "approved" | "code_issued" | "revoked";
  expires_at: string;
  created_at: string;
  accepted_at?: string | null;
  approved_at?: string | null;
  issued_at?: string | null;
  registered_device_uuid?: string | null;
  tenant_device_id?: string | null;
  registered_employee_id?: string | null;
  enrolled_at?: string | null;
  recovery_authorized_device_uuid?: string | null;
  recovery_authorized_at?: string | null;
  recovery_pending_expires_at?: string | null;
  recovery_confirmed_at?: string | null;
  retry_count?: number;
};

const base = (id: string) => `/workspaces/${id}/device-setup`;
export const deviceSetupService = {
  list: (id: string) => api.get<{ invitations: DeviceSetupInvitation[] }>(base(id)),
  listMine: (id: string) => api.get<{ invitations: DeviceSetupInvitation[] }>(`${base(id)}/mine`),
  create: (id: string, input: {member_user_id: string; job_function: string; installation_method: "employee" | "managed"}) =>
    api.post<DeviceSetupInvitation>(base(id), input),
  accept: (id: string, inviteId: string) => api.post<DeviceSetupInvitation>(`${base(id)}/${inviteId}/accept`, {}),
  approve: (id: string, inviteId: string) => api.post<DeviceSetupInvitation>(`${base(id)}/${inviteId}/approve`, {}),
  revoke: (id: string, inviteId: string) => api.post<DeviceSetupInvitation>(`${base(id)}/${inviteId}/revoke`, {}),
  recoveryCandidates: (id: string, inviteId: string) =>
    api.get<{ devices: { device_uuid: string; hostname: string; status: string }[] }>(`${base(id)}/${inviteId}/recovery-candidates`),
  authorizeRecovery: (id: string, inviteId: string, deviceUuid: string) =>
    api.post<DeviceSetupInvitation>(`${base(id)}/${inviteId}/authorize-recovery`, { device_uuid: deviceUuid }),
  cancelRecovery: (id: string, inviteId: string) =>
    api.post<DeviceSetupInvitation>(`${base(id)}/${inviteId}/cancel-recovery`, {}),
  retryCode: (id: string, inviteId: string) => api.post<{ activation_code: string; expires_at: string; instructions: string }>(`${base(id)}/${inviteId}/retry-code`, {}),
  issueCode: (id: string, inviteId: string) => api.post<{ activation_code: string; expires_at: string; instructions: string }>(`${base(id)}/${inviteId}/issue-code`, {}),
};
