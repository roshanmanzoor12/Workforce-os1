import type { ReactNode } from "react";
import { DeviceInvitationPopup } from "@/components/devices/device-invitation-popup";

import { WorkspaceShell } from "@/components/app-shell/workspace-shell";
import { WorkspaceProvider } from "@/contexts/workspace-context";
import { ChatLiveSync } from "@/components/chat/chat-live-sync";
import { IncomingCallHost } from "@/components/chat/incoming-call-host";
import { EmployeeScreenShareInbox } from "@/components/monitoring/employee-screen-share-inbox";
import { MonitoringConsentGate } from "@/components/monitoring/monitoring-consent-gate";
import { VerifiedWorkSession } from "@/components/monitoring/verified-work-session";
import { LiveScreenAutoFlow } from "@/components/monitoring/live-screen-auto-flow";

interface WorkspaceLayoutProps {
  children: ReactNode;
}

export default function WorkspaceLayout({
  children,
}: WorkspaceLayoutProps) {
  return (
    <WorkspaceProvider>
      <WorkspaceShell>
        {children}
      </WorkspaceShell>

      <ChatLiveSync />
      <IncomingCallHost />
      <div className="wfos-work-dock" style={{ position: "fixed", right: 16, bottom: 16, zIndex: 85, display: "flex", flexDirection: "column", alignItems: "flex-end", justifyContent: "flex-end", gap: 8, maxWidth: "calc(100vw - 32px)" }}>
        <VerifiedWorkSession />
        <MonitoringConsentGate />
      </div>
      <DeviceInvitationPopup />
      <EmployeeScreenShareInbox />
      <LiveScreenAutoFlow />
    </WorkspaceProvider>
  );
}
