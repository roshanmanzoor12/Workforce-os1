using System.Drawing;
using System.Windows.Forms;
using WorkforceOS.Agent.Runtime;

namespace WorkforceOS.ScreenCompanion;

internal static class CompanionDiagnostics
{
    private static readonly object Gate = new();
    private static readonly string PathName = System.IO.Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData),
        "WorkforceOS", "logs", "screen-companion.log");
    public static void Log(string message)
    {
        try
        {
            lock (Gate)
            {
                System.IO.Directory.CreateDirectory(System.IO.Path.GetDirectoryName(PathName)!);
                System.IO.File.AppendAllText(PathName, $"{DateTimeOffset.Now:O} {message}{Environment.NewLine}");
            }
        }
        catch { }
    }
}

internal static class Program
{
    [STAThread]
    private static void Main()
    {
        ApplicationConfiguration.Initialize();
        Application.Run(new SharingWindow());
    }
}

internal sealed class SharingWindow : Form
{
    private readonly Label _status = new();
    private readonly Button _start = new();
    private readonly Button _stop = new();
    private readonly PictureBox _preview = new();
    private readonly System.Windows.Forms.Timer _timer = new();
    private readonly NotifyIcon _tray = new();
    private readonly IncomingRequestPipe _requestPipe;
    private readonly SynchronizationContext _uiContext;
    private bool _allowDisplay;
    private Guid _approvedSession;
    private DateTimeOffset _approvalExpiry;
    private DateTimeOffset _captureExpiry;
    private bool _locked;
    protected override bool ShowWithoutActivation => true;
    protected override void SetVisibleCore(bool value) => base.SetVisibleCore(value && _allowDisplay);
    private void OpenControls()
    {
        _allowDisplay = true;
        WindowState = FormWindowState.Normal;
        Show();
    }
    private bool _sharing;
    private bool _permissionCheckInFlight;
    private long _permissionGeneration;
    // WFOS_3B_NATIVE_PUBLISHER: sender exists only while employee-authorized sharing is active.
    private RemoteFramePublisher? _publisher;
    // WFOS_V9_EMPLOYEE_STOP_REVOCATION: credentials are never logged or displayed.
    private Guid _remoteSessionId;
    private string? _remoteApiBase;
    private string? _remoteDeviceUuid;
    private string? _remoteDeviceSecret;

    private readonly string _remoteUrl = Environment.GetEnvironmentVariable("WFOS_SCREEN_SEND_URL") ?? "";

    public SharingWindow()
    {
        CompanionDiagnostics.Log("companion process started");
        _uiContext = SynchronizationContext.Current ?? new WindowsFormsSynchronizationContext();
        Text = "WorkforceOS â€” Employee Screen Sharing";
        // WFOS_V18_MINI_SHARING_OVERLAY: employee-visible status + Stop Sharing.
        // No separate desktop preview. The authorized owner uses the web viewer.

        _status.Text = "Screen sharing is OFF â€” no desktop frames are captured";
        _status.AutoSize = false;
        _status.Height = 42;
        _status.Dock = DockStyle.Top;
        _status.TextAlign = ContentAlignment.MiddleCenter;
        _status.Font = new Font(Font.FontFamily, 10, FontStyle.Bold);

        var controlRow = new FlowLayoutPanel { Dock = DockStyle.Top, Height = 50, Padding = new Padding(12, 6, 0, 0) };
        _start.Text = "Start local preview (consent)";
        _start.Width = 230;
        _start.Height = 32;
        _start.Click += (_, _) => StartPreview();
        _start.Visible = false;
        _stop.Text = "Stop sharing";
        _stop.Width = 160;
        _stop.Height = 32;
        _stop.Enabled = false;
        _stop.Click += (_, _) => StopPreview();
        controlRow.Controls.Add(_stop);
        Width = 420;
        Height = 160;
        TopMost = true;
        FormBorderStyle = FormBorderStyle.FixedToolWindow;
        MinimizeBox = false;
        MaximizeBox = false;
        StartPosition = FormStartPosition.Manual;
        var area = Screen.PrimaryScreen?.WorkingArea ?? new Rectangle(0, 0, 800, 600);
        Location = new Point(area.Right - Width - 16, area.Top + 16);

        _preview.Dock = DockStyle.Fill;
        _preview.SizeMode = PictureBoxSizeMode.Zoom;
        _preview.BackColor = Color.FromArgb(20, 23, 29);
        // Never create a second desktop preview in the employee UI.
        Controls.Add(controlRow);
        Controls.Add(_status);

        _timer.Interval = 500;
        _timer.Tick += async (_, _) => await CheckPermissionAndCaptureAsync();
        _tray.Icon = SystemIcons.Application;
        _tray.Text = "WorkforceOS sharing is OFF";
        _tray.Visible = true;
        _tray.DoubleClick += (_, _) => OpenControls();
        var menu = new ContextMenuStrip();
        menu.Items.Add("Open WorkforceOS sharing", null, (_, _) => OpenControls());
        menu.Items.Add("Stop sharing", null, (_, _) => StopPreview());
        menu.Items.Add("Exit", null, (_, _) => Close());
        _tray.ContextMenuStrip = menu;
        _requestPipe = new IncomingRequestPipe(async (sessionId, expiresAt) =>
        {
            if (IsDisposed) return "decline";
            var completion = new TaskCompletionSource<string>(TaskCreationOptions.RunContinuationsAsynchronously);
            try
            {
                _uiContext.Post(_ =>
                {
                    if (IsDisposed || _locked || _sharing || DateTimeOffset.UtcNow >= expiresAt || completion.Task.IsCompleted) { completion.TrySetResult("decline"); return; }
                    var answer = MessageBox.Show(
                        $"Workspace owner requests viewing your desktop.\n\nSession: {sessionId:D}\nExpires: {expiresAt.LocalDateTime:g}\n\nAccepting starts a screen-sharing session.",
                        "WorkforceOS - Native Screen Request",
                        MessageBoxButtons.YesNo,
                        MessageBoxIcon.Question);

                    if (answer != DialogResult.Yes && !_sharing)
                    {
                        Hide();
                        _allowDisplay = false;
                    }
                    if (answer == DialogResult.Yes && !completion.Task.IsCompleted && !_locked && !_sharing && DateTimeOffset.UtcNow < expiresAt)
                    {
                        unchecked { _permissionGeneration++; }
                        _approvedSession = sessionId;
                        _approvalExpiry = expiresAt;
                        _status.Text = "Screen sharing approved — waiting for connection";
                        _stop.Enabled = true;
                        OpenControls();
                        _timer.Start();
                        completion.TrySetResult(Visible ? "accept" : "decline");
                        return;
                    }
                    completion.TrySetResult("decline");
                }, null);
            }
            catch (Exception ex) { CompanionDiagnostics.Log($"request popup dispatch failed: {ex.Message}"); completion.TrySetResult("decline"); }
            try { return await completion.Task.WaitAsync(TimeSpan.FromSeconds(50)); }
            catch (TimeoutException) { completion.TrySetResult("decline"); return "decline"; }
        }, async (sessionId, apiBase, deviceUuid, deviceSecret, cancellationToken) =>
        {
            if (IsDisposed) return false;
            var completion = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
            _uiContext.Post(_ =>
            {
                if (completion.Task.IsCompleted) return;
                try { completion.TrySetResult(StartRemoteSession(sessionId, apiBase, deviceUuid, deviceSecret)); }
                catch { StopPreview(); completion.TrySetResult(false); }
            }, null);
            try { return await completion.Task.WaitAsync(TimeSpan.FromSeconds(5), cancellationToken); }
            catch (Exception ex) when (ex is TimeoutException or OperationCanceledException)
            { completion.TrySetResult(false); _uiContext.Post(_ => StopPreview(), null); return false; }
        }, _ => Task.FromResult(false)); // No automatic/saved approval in R7.
        Microsoft.Win32.SystemEvents.SessionSwitch += OnSessionSwitch;
    }

    private void OnSessionSwitch(object sender, Microsoft.Win32.SessionSwitchEventArgs e)
    {
        var reason = e.Reason;
        _uiContext.Post(_ =>
        {
            if (IsDisposed) return;
            if (reason is Microsoft.Win32.SessionSwitchReason.SessionUnlock or Microsoft.Win32.SessionSwitchReason.SessionLogon)
                _locked = false;
            else if (reason is Microsoft.Win32.SessionSwitchReason.SessionLock or Microsoft.Win32.SessionSwitchReason.SessionLogoff or Microsoft.Win32.SessionSwitchReason.RemoteDisconnect or Microsoft.Win32.SessionSwitchReason.ConsoleDisconnect)
            { _locked = true; StopPreview(); }
        }, null);
    }

    private bool StartRemoteSession(Guid sessionId, string apiBase, string deviceUuid, string deviceSecret)
    {
        // A pipe message alone is never approval. Consume only a matching, fresh local decision.
        if (IsDisposed || _locked || _sharing || _approvedSession != sessionId || !Visible ||
            DateTimeOffset.UtcNow >= _approvalExpiry || !Guid.TryParse(deviceUuid, out _) ||
            string.IsNullOrWhiteSpace(deviceSecret) || !Uri.TryCreate(apiBase, UriKind.Absolute, out var uri) ||
            (uri.Scheme != Uri.UriSchemeHttps && !(uri.Scheme == Uri.UriSchemeHttp && uri.IsLoopback)) ||
            !string.IsNullOrEmpty(uri.UserInfo)) return false;
        unchecked { _permissionGeneration++; }
        _captureExpiry = _approvalExpiry;
        _approvedSession = Guid.Empty;
        _remoteSessionId = sessionId;
        _remoteApiBase = apiBase;
        _remoteDeviceUuid = deviceUuid;
        _remoteDeviceSecret = deviceSecret;
        _publisher = new RemoteFramePublisher(apiBase, sessionId, deviceUuid, deviceSecret,
            terminalId => _uiContext.Post(_ =>
            {
                if (!IsDisposed && _sharing && _remoteSessionId == terminalId) StopPreview();
            }, null));
        _sharing = true;
        _status.Text = "SCREEN SHARING ACTIVE — Stop sharing to end";
        _status.ForeColor = Color.DarkRed;
        _tray.Text = "WorkforceOS screen sharing ACTIVE";
        _stop.Enabled = true;
        OpenControls();
        if (!Visible) { StopPreview(); return false; }
        _timer.Start();
        return true;
    }

    private void StartPreview(bool askForConsent = true)
    {
        if (_sharing) return;
        var answer = askForConsent ? MessageBox.Show(
            (_remoteUrl.Length > 0 ? "Start employee-visible REMOTE screen sharing to the configured WorkforceOS relay? Your screen will be transmitted to authorized viewers. STOP SHARING ends capture and transmission." : "Start employee-visible LOCAL desktop preview? No remote relay is configured. You can stop any time."),
            "Authorize screen preview", MessageBoxButtons.YesNo, MessageBoxIcon.Question) : DialogResult.Yes;
        if (answer != DialogResult.Yes) return;
        _sharing = true;
        // Manual local preview has no remote session; owner sessions use StartRemoteSession.
        _publisher = null;
        _tray.Text = "WorkforceOS LOCAL preview ACTIVE";
        _start.Enabled = false;
        _stop.Enabled = true;
        _timer.Start();
        _ = CheckPermissionAndCaptureAsync();
    }

    // One outstanding check; stop invalidates any result still in flight.
    private async Task CheckPermissionAndCaptureAsync()
    {
        if (_permissionCheckInFlight || IsDisposed || Disposing ||
            (!_sharing && _approvedSession == Guid.Empty)) return;
        _permissionCheckInFlight = true;
        long generation = _permissionGeneration;
        try
        {
            bool allowed = await LocalObservationPermission.CheckAsync(CancellationToken.None);
            if (IsDisposed || Disposing || generation != _permissionGeneration) return;
            if (!allowed) { StopPreview(); return; }
            CaptureFrame();
        }
        catch
        {
            if (!IsDisposed && !Disposing && generation == _permissionGeneration) StopPreview();
        }
        finally { _permissionCheckInFlight = false; }
    }

    private void CaptureFrame()
    {
        if (!_sharing)
        {
            if (_approvedSession != Guid.Empty && (_locked || !Visible || DateTimeOffset.UtcNow >= _approvalExpiry)) StopPreview();
            return;
        }
        if (_locked || !Visible || WindowState == FormWindowState.Minimized ||
            (_remoteSessionId != Guid.Empty && (DateTimeOffset.UtcNow >= _captureExpiry || _publisher?.IsRunning != true)))
        { StopPreview(); return; }
        try
        {
            var bounds = Screen.PrimaryScreen?.Bounds ?? throw new InvalidOperationException("No primary display found.");
            using var bitmap = new Bitmap(bounds.Width, bounds.Height);
            using (var graphics = Graphics.FromImage(bitmap))
                graphics.CopyFromScreen(bounds.Location, Point.Empty, bounds.Size);
            // No employee-side image rendering: publisher handles authorized frames.
            if (_publisher is not null)
            {
                // Bitmap clone survives CaptureFrame return; publishing never blocks UI thread.
                var remoteFrame = (Image)bitmap.Clone();
                var publisher = _publisher;
                _ = System.Threading.Tasks.Task.Run(async () =>
                {
                    try { if (publisher is not null) await publisher.SendAsync(remoteFrame); }
                    finally { remoteFrame.Dispose(); }
                });
            }
        }
        catch (Exception ex)
        {
            StopPreview();
            MessageBox.Show($"Desktop capture stopped: {ex.Message}", "Capture error", MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }

    private void StopPreview()
    {
        // Reject late permission responses from the ended session before any network call.
        unchecked { _permissionGeneration++; }
        // Capture stops synchronously. Server revocation follows over authenticated HTTPS.
        _approvedSession = Guid.Empty;
        _approvalExpiry = default;
        var sessionId = _remoteSessionId;
        var apiBase = _remoteApiBase;
        var deviceUuid = _remoteDeviceUuid;
        var deviceSecret = _remoteDeviceSecret;
        _remoteSessionId = Guid.Empty;
        _remoteApiBase = null;
        _remoteDeviceUuid = null;
        _remoteDeviceSecret = null;
        if (sessionId != Guid.Empty && apiBase is not null &&
            deviceUuid is not null && deviceSecret is not null)
        {
            _ = RevokeRemoteSessionAsync(sessionId, apiBase, deviceUuid, deviceSecret);
        }
        _timer.Stop();
        _sharing = false;
        _publisher?.Stop();
        _publisher = null;
        _status.Text = "Screen sharing is OFF â€” no desktop frames are captured";
        _status.ForeColor = SystemColors.ControlText;
        _tray.Text = "WorkforceOS sharing is OFF";
        _start.Enabled = true;
        _stop.Enabled = false;
        // Idle: large app window stays hidden; employee can reopen controls in tray.
        Hide();
        _allowDisplay = false;
        var old = _preview.Image;
        _preview.Image = null;
        old?.Dispose();
    }

    private static async Task RevokeRemoteSessionAsync(
        Guid sessionId, string apiBase, string deviceUuid, string deviceSecret)
    {
        try
        {
            using var client = new HttpClient(new HttpClientHandler { AllowAutoRedirect = false }) { Timeout = TimeSpan.FromSeconds(8) };
            using var request = new HttpRequestMessage(
                HttpMethod.Post,
                $"{apiBase.TrimEnd('/')}/api/v1/device-agent/live-screen/{sessionId:D}/stop");
            request.Headers.TryAddWithoutValidation("X-Device-UUID", deviceUuid);
            request.Headers.TryAddWithoutValidation("X-Device-Secret", deviceSecret);
            using var response = await client.SendAsync(request);
            CompanionDiagnostics.Log($"employee stop revocation session={sessionId:D} status={(int)response.StatusCode}");
        }
        catch (Exception ex)
        {
            CompanionDiagnostics.Log($"employee stop revocation retry needed session={sessionId:D} type={ex.GetType().Name}");
        }
    }

    protected override void OnFormClosing(FormClosingEventArgs e)
    {
        Microsoft.Win32.SystemEvents.SessionSwitch -= OnSessionSwitch;
        StopPreview();
        _tray.Visible = false;
        _tray.Dispose();
        _requestPipe.Dispose();
        _timer.Dispose();
        base.OnFormClosing(e);
    }
}
