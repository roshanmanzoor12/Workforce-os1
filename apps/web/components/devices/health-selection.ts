// Registered device record IDs only. Never use hostname or installation identifiers.
export function isRecordId(value: string | null | undefined): value is string {
  return typeof value === "string" && /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(value);
}
export function healthHref(workspaceId: string, deviceId: string): string | null {
  if (!isRecordId(workspaceId) || !isRecordId(deviceId)) return null;
  return "/devices/component-health?" + new URLSearchParams({workspace_id:workspaceId,device_id:deviceId}).toString();
}
export function selection(workspaceId: string, requestedWorkspace: string | null, deviceId: string | null) {
  if (requestedWorkspace === null && deviceId === null) return {valid:true,deviceId:null};
  if (requestedWorkspace !== workspaceId || !isRecordId(deviceId)) return {valid:false,deviceId:null};
  return {valid:true,deviceId:deviceId.toLowerCase()};
}
export function eligibleRow(device: {employee_id:string|null;is_active:boolean;status:string}) {
  return !!device.employee_id && device.is_active === true && !["revoked","disabled","pending"].includes(device.status);
}
export function exactItems<T extends {device_id:string}>(items:T[], selected:string|null):boolean {
  return selected === null || (items.length <= 1 && items.every(d=>typeof d.device_id === "string" && d.device_id.toLowerCase() === selected));
}
