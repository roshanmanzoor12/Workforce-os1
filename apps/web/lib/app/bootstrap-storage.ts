import { getAuthSession } from "@/lib/auth/session";
import { readUserWorkspacePreference, writeUserWorkspacePreference } from "@/lib/workspace/user-preference";

export function getLastWorkspaceId(): string | null {
  return readUserWorkspacePreference(getAuthSession()?.user?.id, "id");
}
export function saveLastWorkspaceId(workspaceId: string): void {
  writeUserWorkspacePreference(getAuthSession()?.user?.id, "id", workspaceId);
}
export function clearLastWorkspaceId(): void {
  writeUserWorkspacePreference(getAuthSession()?.user?.id, "id", null);
}
