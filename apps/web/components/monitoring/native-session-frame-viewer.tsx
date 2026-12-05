"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api/client";

type FrameResponse = { status: string; sequence: number; jpeg_base64: string | null };
type Props = { workspaceId: string; sessionId: string; paused?: boolean; compact?: boolean; expiresAt?: string | null };

// A keyed child prevents a frame from a previous session being painted during a switch.
export default function NativeSessionFrameViewer(props: Props) {
  return <FramePoller key={`${props.workspaceId}:${props.sessionId}:${Boolean(props.paused)}`} {...props} />;
}

function FramePoller({ workspaceId, sessionId, paused = false, compact = false, expiresAt }: Props) {
  const [frame, setFrame] = useState<string | null>(null);
  const [state, setState] = useState("Waiting for authorized native frames…");
  useEffect(() => {
    if (paused || !workspaceId || !sessionId) return;
    let disposed = false, busy = false, sequence = 0, lastFrameAt = 0;
    let controller: AbortController | null = null;
    const expired = () => Boolean(expiresAt && (!Number.isFinite(Date.parse(expiresAt)) || Date.now() >= Date.parse(expiresAt)));
    const clear = (message: string) => { setFrame(null); setState(message); lastFrameAt = 0; };
    const hide = () => {
      if (document.hidden) {
        controller?.abort();
        clear("Viewer inactive while this tab is hidden.");
      }
    };
    const poll = async () => {
      if (disposed || busy || document.hidden) return;
      if (expired()) { clear("Session expired."); return; }
      busy = true;
      const request = new AbortController();
      controller = request;
      const timeout = window.setTimeout(() => request.abort(), 4500);
      try {
        const result = await api.request<FrameResponse>(
          `/workspaces/${encodeURIComponent(workspaceId)}/live-monitoring/live-sessions/${encodeURIComponent(sessionId)}/native-frame?after=${sequence}`,
          { method: "GET", signal: request.signal, cache: "no-store" },
        );
        if (disposed || request.signal.aborted || document.hidden || expired()) return;
        if (result.status !== "active") { clear("Session is no longer authorized or active."); return; }
        if (typeof result.jpeg_base64 === "string" && result.jpeg_base64.length > 0 && result.jpeg_base64.length <= 1200000 && result.sequence > sequence) {
          lastFrameAt = performance.now();
          sequence = result.sequence;
          setFrame(`data:image/jpeg;base64,${result.jpeg_base64}`);
          setState("Receiving authorized native frames");
        }
      } catch {
        if (!disposed) clear("Native frame unavailable or authorization changed.");
      } finally {
        window.clearTimeout(timeout);
        if (controller === request) controller = null;
        busy = false;
      }
    };
    document.addEventListener("visibilitychange", hide);
    void poll();
    const interval = window.setInterval(() => void poll(), compact ? 1500 : 900);
    const watchdog = window.setInterval(() => {
      if (expired()) { controller?.abort(); clear("Session expired."); }
      else if (lastFrameAt && performance.now() - lastFrameAt > 5000) clear("Native frames unavailable or stale.");
    }, 250);
    return () => { disposed = true; controller?.abort(); window.clearInterval(interval); window.clearInterval(watchdog); document.removeEventListener("visibilitychange", hide); };
  }, [workspaceId, sessionId, paused, compact, expiresAt]);
  return <div style={{ width: "100%", minHeight: compact ? 160 : 390, background: "#090b10", position: "relative", display: "grid", placeItems: "center", overflow: "hidden" }}>
    {!paused && frame ? <>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src={frame} alt="Employee-authorized native desktop stream" style={{ display: "block", width: "100%", maxHeight: compact ? 240 : "75vh", objectFit: "contain" }} />
      <span style={{ position: "absolute", bottom: 8, left: 8, padding: "3px 7px", borderRadius: 5, background: "#101827dd", color: "white", fontSize: 11 }}>{state}</span>
    </> : <p role="status" style={{ padding: 20, textAlign: "center", color: "#cbd5e1" }}>{paused ? "Viewer paused" : state}</p>}
  </div>;
}
