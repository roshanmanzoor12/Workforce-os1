using WorkforceOS.Agent.Runtime;
namespace WorkforceOS.Agent.Tests.LiveScreen;
public sealed class NativeRuntimeGateTests
{
    [Fact]
    public async Task RepeatedClosedUpdatesDoNotStrandWaiter()
    {
        var gate = new AgentRuntimeGate();
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(2));
        var waiter = gate.WaitUntilActiveAsync(timeout.Token);
        gate.SetActive(false);
        Assert.False(gate.IsActive);
        gate.SetActive(true);
        await waiter;
        Assert.True(gate.IsActive);
        gate.SetActive(false);
        Assert.False(gate.IsActive);
    }
    [Fact]
    public async Task RevocationRequiresFreshAuthorization()
    {
        var gate = new AgentRuntimeGate();
        gate.SetActive(true);
        gate.SetActive(false);
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(2));
        var waiter = gate.WaitUntilActiveAsync(timeout.Token);
        Assert.False(waiter.IsCompleted);
        gate.SetActive(true);
        await waiter;
        Assert.True(gate.IsActive);
    }
    [Fact]
    public async Task ExpiredLeaseThenExplicitCloseDoesNotStrandWaiter()
    {
        long now = 1000;
        var gate = new AgentRuntimeGate(() => now);
        gate.SetActive(true);
        now += 30001;
        Assert.False(gate.IsActive);
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(2));
        var waiter = gate.WaitUntilActiveAsync(timeout.Token);
        Assert.False(waiter.IsCompleted);
        gate.SetActive(false);
        gate.SetActive(true);
        await waiter;
        Assert.True(gate.IsActive);
    }
    [Fact]
    public async Task CancelledWaitNeverReturnsAsAuthorized()
    {
        var gate = new AgentRuntimeGate();
        using var timeout = new CancellationTokenSource();
        timeout.Cancel();
        await Assert.ThrowsAnyAsync<OperationCanceledException>(() => gate.WaitUntilActiveAsync(timeout.Token));
    }
}
