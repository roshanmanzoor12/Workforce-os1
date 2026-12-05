"""Execute actual ingestion guard body with synthetic rows; inspect native wiring only."""
import test_work_proof as w
import unittest, ast, uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

class AgeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc)
        self.employee,self.device,self.user,self.login = [uuid.uuid4() for _ in range(4)]
        self.row = NS(id=uuid.uuid4(),state='active',user_id=self.user,employee_id=self.employee,
            client_session_id=w.binding.lease_key(self.login,self.device,'tab-test'),
            started_at=self.now-timedelta(hours=2),last_heartbeat_at=self.now-timedelta(seconds=1))
        self.db=NS(scalar=AsyncMock(side_effect=[NS(employee_id=self.employee),self.row]))
        self.auth=NS(device_id=uuid.uuid4(),device_uuid=self.device)
    def guard(self, clocks=None):
        values=iter(clocks or [self.now,self.now]);return w.route(w.base/'ingestion_guard.py','require_work_ingestion',dict(
            datetime=NS(now=lambda tz:next(values)),timezone=timezone,timedelta=timedelta,
            HTTPException=w.HTTPException,select=w.select,Device=w.Device,AgentRuntimeSession=w.AgentRuntimeSession,
            active_runtime_id=AsyncMock(return_value=self.row.id),current_eligibility=AsyncMock(return_value=('eligible',self.device,self.now-timedelta(hours=3))),
            belongs_to_assignment=w.binding.belongs_to_assignment,work_fresh=w.proof.work_fresh,as_utc=w.proof.utc))
    async def test_old_rejected_before_database(self):
        with self.assertRaises(w.HTTPException):await self.guard()(self.db,self.auth,self.now-timedelta(seconds=61))
        self.db.scalar.assert_not_awaited()
    async def test_naive_rejected(self):
        with self.assertRaises(w.HTTPException):await self.guard()(self.db,self.auth,self.now.replace(tzinfo=None))
        self.db.scalar.assert_not_awaited()
    async def test_future_rejected(self):
        with self.assertRaises(w.HTTPException):await self.guard()(self.db,self.auth,self.now+timedelta(seconds=6))
        self.db.scalar.assert_not_awaited()
    async def test_fresh_allowed(self):
        await self.guard()(self.db,self.auth,self.now-timedelta(seconds=59))
        self.assertEqual(self.db.scalar.await_count,2)
    async def test_age_boundary_allowed(self):
        await self.guard()(self.db,self.auth,self.now-timedelta(seconds=60))
    async def test_expires_during_row_lock(self):
        with self.assertRaises(w.HTTPException):await self.guard([self.now,self.now+timedelta(seconds=2)])(self.db,self.auth,self.now-timedelta(seconds=59))
        self.assertEqual(self.db.scalar.await_count,2)

class WiringTests(unittest.TestCase):
    def text(self,k):return (w.root/k).read_text(encoding='utf-8-sig')
    def test_activity_discard_and_local_veto(self):
        s=self.text('agent/WorkforceOS.Agent/Activity/ActivityBackendReportingWorker.cs')
        self.assertLess(s.index('LocalObservationPermission.CheckAsync'),s.index('.TryReportLatestAsync('));self.assertEqual(s.count('_backendReporter.DiscardPending();'),2)
    def test_application_discard_and_local_veto(self):
        s=self.text('agent/WorkforceOS.Agent/AppTracking/AppTrackingBackendReportingWorker.cs')
        self.assertLess(s.index('LocalObservationPermission.CheckAsync'),s.index('.ReportLatestAsync('));self.assertIn('_reporter.DiscardPending();',s)
    def test_website_drops_denied_observation(self):
        s=self.text('agent/WorkforceOS.Agent/WebsiteTracking/WebsiteTrackingBackendReportingWorker.cs')
        i=s.index('LocalObservationPermission.CheckAsync');j=s.index('_reporter.ReportAsync(',i);self.assertIn('continue;',s[i:j]);self.assertNotIn('Task.Delay',s[i:j])
    def test_pending_state_cleared(self):
        for k in ('Activity/ActivityRuntimeState.cs','AppTracking/AppTrackingRuntimeState.cs'):
            s=self.text('agent/WorkforceOS.Agent/'+k);start=s.index('public void DiscardPending()');end=s.index('public void RecordObservation(',start);self.assertIn('lock (_sync)',s[start:end]);self.assertIn('_latestObservation = null;',s[start:end])
    def test_screen_capture_has_local_veto(self):
        s=self.text('agent/WorkforceOS.ScreenCompanion/Program.cs');i=s.index('private async Task CheckPermissionAndCaptureAsync()');j=s.index('private void CaptureFrame()',i)
        self.assertIn('if (!allowed) { StopPreview(); return; }',s[i:j]);self.assertIn('generation != _permissionGeneration',s[i:j]);self.assertEqual(s.count('CaptureFrame();'),1)
        self.assertIn('MessageBoxButtons.YesNo',s);self.assertIn('_approvedSession != sessionId',s)
    def test_upload_has_local_veto(self):
        s=self.text('agent/WorkforceOS.ScreenCompanion/RemoteFramePublisher.cs');self.assertLess(s.index('LocalObservationPermission.CheckAsync'),s.index('var jpeg = Encode(source)'));self.assertLess(s.index('LocalObservationPermission.CheckAsync'),s.index('_http.SendAsync('));self.assertIn('Stop();',s)
    def test_screen_generation_invalidated_on_stop(self):
        s=self.text('agent/WorkforceOS.ScreenCompanion/Program.cs');i=s.index('private void StopPreview()');self.assertLess(s.index('_permissionGeneration++',i),s.index('RevokeRemoteSessionAsync(',i))
    def test_no_new_screen_capture_call(self):
        s=self.text('agent/WorkforceOS.ScreenCompanion/Program.cs');self.assertEqual(s.count('graphics.CopyFromScreen('),1);self.assertIn('if (answer == DialogResult.Yes',s)

if __name__=='__main__':unittest.main(verbosity=2)
