// Per-tab logout barrier: no new runtime heartbeat/start while logout is in flight.
// This is a UI coordination aid, not a server authentication boundary.
let pending = false;
export function beginRuntimeLogout(): void { pending = true; }
export function finishRuntimeLogout(): void { pending = false; }
export function runtimeLogoutPending(): boolean { return pending; }

// Use actual workspace context in this tab, not a cross-tab stored preference.
let current: { userId: string; workspaceId: string } | undefined;
export function registerRuntimeWorkspace(userId: string, workspaceId: string): () => void {
  const registration = { userId, workspaceId };
  current = registration;
  return () => { if (current === registration) current = undefined; };
}
export function currentRuntimeWorkspace(userId: string | null | undefined): string | undefined {
  return current?.userId === userId ? current?.workspaceId : undefined;
}
