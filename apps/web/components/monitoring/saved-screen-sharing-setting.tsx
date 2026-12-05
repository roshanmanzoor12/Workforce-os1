"use client";

import { useEffect, useState } from "react";
import { useWorkspace } from "@/contexts/workspace-context";
import { api } from "@/lib/api/client";

type SavedApproval = { granted: boolean };

/** Read and revoke an old preference. This cannot grant screen capture. */
export function SavedScreenSharingSetting() {
  const { workspaceId, user, mode } = useWorkspace();
  if (!workspaceId || !user || mode !== "workspace") return null;
  return <LegacyApproval key={`${workspaceId}:${user.id}`} workspaceId={workspaceId} />;
}
function LegacyApproval({workspaceId}: {workspaceId: string}) {
  const [granted, setGranted] = useState<boolean | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!workspaceId) { setGranted(null); return; }
    let cancelled = false;
    setGranted(null);
    setError("");
    void api.get<SavedApproval>(`/workspaces/${workspaceId}/live-monitoring/auto-flow/saved-approval`)
      .then(v => { if (!cancelled) setGranted(Boolean(v.granted)); })
      .catch(() => { if (!cancelled) setError("Screen-sharing approval could not be loaded."); });
    return () => { cancelled = true; };
  }, [workspaceId]);

  const changeApproval = async (checked: boolean) => {
    if (!workspaceId || busy || granted === null || checked) return;
    setBusy(true);
    setError("");
    try {
      const result = await api.request<SavedApproval>(
        `/workspaces/${workspaceId}/live-monitoring/auto-flow/saved-approval`,
        { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ granted: checked }) },
      );
      setGranted(Boolean(result.granted));
    } catch {
      setError("Unable to update approval. Please try again.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div data-wfos-screen-approval="v17" style={{ marginTop: 12, paddingTop: 12, borderTop: "1px solid #e7e9ed" }}>
      <label style={{ display: "flex", alignItems: "center", gap: 10, cursor: busy ? "wait" : "pointer", fontWeight: 600, fontSize: 13 }}>
        <input
          type="checkbox"
          checked={granted === true}
          disabled={busy || granted !== true}
          onChange={e => void changeApproval(e.target.checked)}
          aria-label="Revoke previously saved screen-sharing approval"
        />
        Previously saved screen-sharing approval (revocation only)
      </label>
      <p style={{ margin: "6px 0 0", fontSize: 12, lineHeight: 1.45, color: "#62718a" }}>
        Every native sharing session requires fresh approval. Automatic approval is disabled. Turn off any existing legacy preference to revoke it and end your current sharing sessions.
      </p>
      {error && <p role="alert" style={{ color: "#b42318", fontSize: 12 }}>{error}</p>}
    </div>
  );
}
