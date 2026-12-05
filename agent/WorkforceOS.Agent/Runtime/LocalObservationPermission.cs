using System.Diagnostics;
using System.IO.Pipes;
using System.Runtime.InteropServices;
using Microsoft.Win32.SafeHandles;

namespace WorkforceOS.Agent.Runtime;

// Additional deny-by-default local check. Same-user processes are not a hostile-user security boundary.
// Server ingestion and the existing runtime reporting gate remain independently required.
internal static class LocalObservationPermission
{
    internal static async Task<bool> CheckAsync(CancellationToken cancellationToken)
    {
        try
        {
            using var self = Process.GetCurrentProcess();
            int session = self.SessionId;
            if (!Environment.UserInteractive || session <= 0) return false;
            using var deadline = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
            deadline.CancelAfter(TimeSpan.FromMilliseconds(1000));
            using var pipe = new NamedPipeClientStream(".", LocalPermissionPolicy.PipeName(session),
                PipeDirection.In, PipeOptions.Asynchronous | PipeOptions.CurrentUserOnly);
            await pipe.ConnectAsync(deadline.Token).ConfigureAwait(false);
            if (!GetNamedPipeServerProcessId(pipe.SafePipeHandle, out uint pid) || pid == 0 || pid > int.MaxValue) return false;
            using var peer = Process.GetProcessById((int)pid);
            string expected = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "Programs", "Workforce OS Agent", "Bridge", "WorkforceOS.PairingBridge.exe");
            if (peer.SessionId != session || !string.Equals(peer.MainModule?.FileName, expected, StringComparison.OrdinalIgnoreCase)) return false;
            byte[] response = new byte[1];
            return await pipe.ReadAsync(response.AsMemory(), deadline.Token).ConfigureAwait(false) == 1 &&
                response[0] == 1 && !deadline.IsCancellationRequested;
        }
        catch { return false; }
    }

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool GetNamedPipeServerProcessId(SafePipeHandle pipe, out uint processId);
}
