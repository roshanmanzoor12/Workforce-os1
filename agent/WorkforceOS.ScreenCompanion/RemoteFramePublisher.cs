using System.Drawing;
using System.Drawing.Imaging;
using System.Net.Http.Headers;
using WorkforceOS.Agent.Runtime;

namespace WorkforceOS.ScreenCompanion;

// Publishes only an employee-approved, backend-activated session.
internal sealed class RemoteFramePublisher : IDisposable
{
    private readonly HttpClient _http = new(new HttpClientHandler { AllowAutoRedirect = false }) { Timeout = TimeSpan.FromSeconds(5) };
    private readonly string _apiBase;
    private readonly string _deviceUuid;
    private readonly string _deviceSecret;
    private readonly Guid _sessionId;
    private readonly Action<Guid>? _onTerminal;
    private readonly CancellationTokenSource _stop = new();
    private readonly SemaphoreSlim _gate = new(1, 1);
    private readonly string _logPath;
    private int _stopped;
    private int _consecutiveFailures;
    private long _retryAfterUtcTicks;

    public RemoteFramePublisher(string apiBase, Guid sessionId, string deviceUuid, string deviceSecret, Action<Guid>? onTerminal = null)
    {
        _apiBase = apiBase.TrimEnd('/');
        _sessionId = sessionId;
        _onTerminal = onTerminal;
        _deviceUuid = deviceUuid;
        _deviceSecret = deviceSecret;
        var dir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData), "WorkforceOS", "logs");
        Directory.CreateDirectory(dir);
        _logPath = Path.Combine(dir, "screen-companion.log");
        Log($"publisher started session={sessionId:D} api={_apiBase}");
    }

    public bool IsRunning => Volatile.Read(ref _stopped) == 0;

    public async Task SendAsync(Image source)
    {
        if (Volatile.Read(ref _stopped) != 0 || DateTime.UtcNow.Ticks < Interlocked.Read(ref _retryAfterUtcTicks) || !_gate.Wait(0)) return;
        try
        {
            if (!await LocalObservationPermission.CheckAsync(_stop.Token))
            {
                Stop();
                _onTerminal?.Invoke(_sessionId);
                return;
            }
            if (_stop.IsCancellationRequested) return;
            var jpeg = Encode(source);
            if (jpeg is null || _stop.IsCancellationRequested) return;
            using var request = new HttpRequestMessage(HttpMethod.Post, $"{_apiBase}/api/v1/device-agent/live-screen/{_sessionId:D}/native-frame");
            request.Headers.TryAddWithoutValidation("X-Device-UUID", _deviceUuid);
            request.Headers.TryAddWithoutValidation("X-Device-Secret", _deviceSecret);
            request.Content = new ByteArrayContent(jpeg);
            request.Content.Headers.ContentType = new MediaTypeHeaderValue("image/jpeg");
            using var response = await _http.SendAsync(request, _stop.Token);
            if (response.IsSuccessStatusCode)
            {
                Interlocked.Exchange(ref _consecutiveFailures, 0);
                Interlocked.Exchange(ref _retryAfterUtcTicks, 0);
                return;
            }
            Log($"Frame upload rejected status={(int)response.StatusCode}; stopping sharing.");
            Stop();
            _onTerminal?.Invoke(_sessionId);
        }
        catch (OperationCanceledException) when (_stop.IsCancellationRequested) { }
        catch (Exception ex)
        {
            Log($"Frame upload unavailable ({ex.GetType().Name}); stopping sharing.");
            Stop();
            _onTerminal?.Invoke(_sessionId);
        }
        finally { _gate.Release(); }
    }

    private static byte[]? Encode(Image source)
    {
        foreach (var width in new[] { 1280, 1024, 800 })
        {
            var height = Math.Max(1, (int)Math.Round(source.Height * (double)Math.Min(width, source.Width) / source.Width));
            using var small = new Bitmap(source, new Size(Math.Min(width, source.Width), height));
            using var stream = new MemoryStream();
            var codec = ImageCodecInfo.GetImageEncoders().FirstOrDefault(c => c.MimeType == "image/jpeg");
            if (codec is null) return null;
            using var quality = new EncoderParameters(1);
            quality.Param[0] = new EncoderParameter(System.Drawing.Imaging.Encoder.Quality, 60L);
            small.Save(stream, codec, quality);
            if (stream.Length <= 850_000) return stream.ToArray();
        }
        return null;
    }

    private void Log(string message)
    {
        try { File.AppendAllText(_logPath, $"{DateTimeOffset.Now:O} {message}{Environment.NewLine}"); } catch { }
    }
    private static string Trim(string value) => value.Length > 300 ? value[..300] : value;

    public void Stop()
    {
        if (Interlocked.Exchange(ref _stopped, 1) != 0) return;
        Log($"publisher stopped session={_sessionId:D}");
        _stop.Cancel();
        _http.Dispose();
    }

    public void Dispose() { Stop(); /* In-flight SendAsync may still release the gate. */ }
}
