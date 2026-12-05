import argparse,sys,unittest,json
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('--root',required=True,type=Path);p.add_argument('--installed',action='store_true');a,rest=p.parse_known_args();sys.argv=[sys.argv[0],*rest]
r=a.root if a.installed else Path(__file__).resolve().parents[1]/'payload'
b=r/'WorkforceOS-AutoEnroll-Next/bridge'; n=r/'agent/WorkforceOS.Agent'
proof=(b/'WorkSessionProof.cs').read_text(); server=(b/'LocalPermissionServer.cs').read_text(); client=(n/'Runtime/LocalObservationPermission.cs').read_text();policy=(n/'Runtime/LocalPermissionPolicy.cs').read_text()
class Tests(unittest.TestCase):
 def test_initial_confirmation_not_enough(self):
  self.assertEqual(proof.count('grant.ServerRenewalSeen = true;'),1)
  self.assertIn('grant.ServerRenewalSeen && LocalPermissionPolicy.Fresh',proof)
  self.assertIn('if (!ReferenceEquals(current, grant)) return null;',proof)
 def test_visible_grant_and_identity(self):
  self.assertIn('ReferenceEquals(current, grant) && grant.PanelReady',proof)
  self.assertIn('!WindowsSessionIdentity.StillMatches(grant.Session)) return false',proof)
 def test_bounded_age(self): self.assertIn('age >= TimeSpan.Zero && age < TimeSpan.FromSeconds(25)',policy)
 def test_local_stop(self): self.assertLess(proof.index('current = null;'),proof.index('return await Task.Run(async'))
 def test_same_user(self):
  for text in (client,server):self.assertIn('PipeOptions.CurrentUserOnly',text)
 def test_same_session(self):
  self.assertIn('peer.SessionId != session',client);self.assertIn('peerSession == (uint)session',server)
 def test_expected_peer(self): self.assertIn('peer.MainModule?.FileName, expected',client)
 def test_no_permission_on_error(self):
  self.assertIn('catch { return false; }',client);self.assertIn('deadline.CancelAfter(TimeSpan.FromMilliseconds(1000))',client)
 def test_read_only_protocol(self):
  self.assertIn('PipeDirection.Out',server);self.assertIn('PipeDirection.In',client);self.assertIn('allowed ? (byte)1 : (byte)0',server)
  self.assertNotIn('DeviceSecret',server+client)
 def test_activity_guard(self):
  s=(n/'Activity/ActivitySessionHelperRunner.cs').read_text();self.assertLess(s.index('LocalObservationPermission.CheckAsync'),s.index('.GetSnapshot()'));self.assertLess(s.rindex('LocalObservationPermission.CheckAsync'),s.index('.SendAsync('));self.assertEqual(s.count('LocalObservationPermission.CheckAsync'),2)
 def test_application_guard(self):
  s=(n/'AppTracking/AppTrackingSessionHelperRunner.cs').read_text();self.assertLess(s.index('LocalObservationPermission.CheckAsync'),s.index('.GetForegroundApplication('));self.assertLess(s.rindex('LocalObservationPermission.CheckAsync'),s.index('.SendAsync('));self.assertEqual(s.count('LocalObservationPermission.CheckAsync'),2)
 def test_website_forward_guard(self):
  s=(n/'WebsiteTracking/BrowserNativeHostCommand.cs').read_text();self.assertLess(s.index('LocalObservationPermission.CheckAsync'),s.index('_validator.TryConvert('));self.assertLess(s.rindex('LocalObservationPermission.CheckAsync'),s.index('_pipeClient.SendAsync('));self.assertEqual(s.count('LocalObservationPermission.CheckAsync'),2)
 def test_no_new_collector_launch(self):
  self.assertNotIn('Process.Start',server+client);self.assertNotIn('ScreenCapture',server+client)
if __name__=='__main__':unittest.main(verbosity=2)
