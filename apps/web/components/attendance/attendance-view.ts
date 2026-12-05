export function estimateInterval(lastEvent: string | null, serverTime: string, received: number, now: number): number | null {
  if (!lastEvent) return null;
  const start = Date.parse(lastEvent), server = Date.parse(serverTime);
  if (![start, server, received, now].every(Number.isFinite) || server < start || now < received) return null;
  const ms = server - start + now - received;
  if (ms > 86400000) return null;
  return Math.floor(ms / 1000);
}
export function formatInterval(seconds: number): string {
  const whole = Math.max(0, Math.floor(seconds));
  return [Math.floor(whole / 3600), Math.floor(whole % 3600 / 60), whole % 60].map(n => String(n).padStart(2, "0")).join(":");
}
