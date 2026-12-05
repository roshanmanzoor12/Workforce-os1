using System.Threading;

namespace WorkforceOS.Agent.Runtime;

/// <summary>
/// Server-authoritative gate for employee monitoring workers.
/// It starts closed so tracking cannot run before an employee runtime lease exists.
/// </summary>
public sealed class AgentRuntimeGate
{
    private readonly object _sync = new();
    private TaskCompletionSource<bool> _active = NewSource();
    private volatile bool _isActive;

    private long _deadline;
    private readonly Func<long> _clock;
    public AgentRuntimeGate() : this(() => Environment.TickCount64) { }
    public AgentRuntimeGate(Func<long> monotonicClock) => _clock = monotonicClock;
    public bool IsActive => _isActive && _clock() < Interlocked.Read(ref _deadline);

    public void SetActive(bool active)
    {
        lock (_sync)
        {
            if (active) Interlocked.Exchange(ref _deadline, _clock() + 30000);
            else Interlocked.Exchange(ref _deadline, 0);
            // WFOS_V5_RUNTIME_GATE: retain the pending waiter while already inactive.
            if (_isActive == active)
            {
                if (active) _active.TrySetResult(true);
                return;
            }
            _isActive = active;

            if (active)
            {
                _active.TrySetResult(true);
            }
            else
            {
                // Preserve a waiter already re-armed after local lease expiry.
                if (_active.Task.IsCompleted) _active = NewSource();
            }
        }
    }

    public async Task WaitUntilActiveAsync(CancellationToken cancellationToken)
    {
        while (true)
        {
            cancellationToken.ThrowIfCancellationRequested();
            Task waitTask;
            lock (_sync)
            {
                if (IsActive)
                {
                    return;
                }
                // A completed waiter can outlive the lease. Re-arm until next heartbeat.
                if (_active.Task.IsCompleted) _active = NewSource();

                waitTask = _active.Task;
            }

            await waitTask.WaitAsync(cancellationToken);
        }
    }

    private static TaskCompletionSource<bool> NewSource() =>
        new(TaskCreationOptions.RunContinuationsAsynchronously);
}
