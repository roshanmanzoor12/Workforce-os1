"""Static source-wiring checks. Actual C# policy executes in separate .NET test project."""
import argparse, sys, unittest
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('--root',required=True,type=Path);p.add_argument('--installed',action='store_true');a,rest=p.parse_known_args();sys.argv=[sys.argv[0],*rest]
root=a.root if a.installed else Path(__file__).resolve().parents[1]/'payload'
bridge=root/'WorkforceOS-AutoEnroll-Next/bridge'
proof=(bridge/'WorkSessionProof.cs').read_text(encoding='utf-8-sig')
windows=(bridge/'WindowsSessionControl.cs').read_text(encoding='utf-8-sig')
policy=(bridge/'SessionLifecyclePolicy.cs').read_text(encoding='utf-8-sig')
class Tests(unittest.TestCase):
    def test_identity_before_approval(self):
        self.assertLess(proof.index('WindowsSessionIdentity.Capture()'),proof.index('int answer = MessageBoxW'))
        self.assertIn('if (answer != 6 || !WindowsSessionIdentity.StillMatches(session))',proof)
    def test_active_console_and_desktop(self):
        for term in ['WTSGetActiveConsoleSessionId()', 'WindowsIdentity.GetCurrent()', 'WTSQuerySessionInformationW(IntPtr.Zero, session, 8', 'Marshal.ReadInt32(buffer) != 0','OpenInputDesktop','"Default"']:
            self.assertIn(term,windows)
    def test_visible_registered_window_before_grant(self):
        self.assertIn('form.Visible && form.NotificationsReady && WindowsSessionIdentity.StillMatches(grant.Session)',proof)
        self.assertIn('grant.PanelReady = eligible;',proof)
        self.assertIn('ReferenceEquals(current, grant) && grant.PanelReady) return grant.Capability',proof)
    def test_registration_failure_revokes(self):
        self.assertIn('if (!NotificationsReady) invalidate();',windows)
    def test_events_revoke_before_dispatch(self):
        body=windows[windows.index('protected override void WndProc'):windows.index('protected override void OnHandleDestroyed')]
        self.assertLess(body.index('invalidate();'),body.index('base.WndProc'))
    def test_handle_destruction_revokes(self):
        body=windows[windows.index('protected override void OnHandleDestroyed'):]
        self.assertLess(body.index('invalidate();'),body.index('WTSUnRegisterSessionNotification(registeredHandle)'))
    def test_renewal_pinned_and_late_response_rejected(self):
        body=proof[proof.index('internal static async Task<string?> RenewAsync'):proof.index('internal static bool LocalObservationPermitted')]
        self.assertEqual(body.count('WindowsSessionIdentity.StillMatches(grant.Session)'),2)
        self.assertIn('CallAsync(id, grant.AgentExe',body)
        self.assertLess(body.index('SessionLifecyclePolicy.Fresh(Stopwatch.GetElapsedTime(grant.LastProof))'),body.index('grant.LastProof = Stopwatch.GetTimestamp()'))
        self.assertIn('if (!ReferenceEquals(current, grant)) return null;',body)
    def test_local_stop_before_network_even_without_ui(self):
        body=proof[proof.index('private static async Task<bool> StopAsync'):proof.index('private static void RunPanel')]
        self.assertLess(body.index('current = null;'),body.index('Task.Run(async'))
        self.assertIn('ConfigureAwait(false)',body)
    def test_identity_remains_local(self):
        self.assertIn('JsonContent.Create(new { challenge_id = challenge })',proof)
        self.assertNotIn('UserSid',proof[proof.index('private static async Task<JsonDocument?> CallAsync'):])
    def test_no_new_capture_or_activation(self):
        for term in ['ScreenCapture','Process.Start','SetValue(','Register-ScheduledTask']:
            self.assertNotIn(term,windows+policy+proof)
if __name__=='__main__':unittest.main(verbosity=2)
