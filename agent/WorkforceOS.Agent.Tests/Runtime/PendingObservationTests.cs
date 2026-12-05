using WorkforceOS.Agent.Activity;
using WorkforceOS.Agent.AppTracking;

namespace WorkforceOS.Agent.Tests.Runtime;

public sealed class PendingObservationTests
{
    [Fact]
    public void ActivityDiscardClearsPendingState()
    {
        var state = new ActivityRuntimeState();
        var now = DateTimeOffset.UtcNow;
        state.RecordObservation(new ActivitySessionObservation {
            SessionId = 1, UserSid = "S-1-5-21-1000-1000-1000-1001",
            State = "active", IdleSeconds = 0, LastInputAt = now, ObservedAt = now });
        state.RecordReported(now);
        state.DiscardPending();
        state.DiscardPending();
        Assert.Null(state.GetLatestObservation());
        var snapshot = state.GetSnapshot();
        Assert.False(snapshot.HasObservation);
        Assert.Null(snapshot.LastReceivedAt);
        Assert.Null(snapshot.LastReportAt);
    }

    [Fact]
    public void ApplicationDiscardClearsPendingState()
    {
        var state = new AppTrackingRuntimeState();
        var now = DateTimeOffset.UtcNow;
        state.RecordObservation(new AppTrackingSessionObservation {
            SessionId = 1, UserSid = "S-1-5-21-1000-1000-1000-1001",
            ProcessName = "synthetic.exe", ObservedAt = now });
        state.RecordReported(now);
        state.DiscardPending();
        state.DiscardPending();
        var snapshot = state.Snapshot();
        Assert.Null(snapshot.LatestObservation);
        Assert.Null(snapshot.LastReceivedAt);
        Assert.Null(snapshot.LastReportedAt);
    }
}
