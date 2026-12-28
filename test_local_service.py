import base64
import datetime as dt
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import local_service as s
import local_wake as w
import local_minute as m
from common import C

T=dt.datetime(2026,12,28,20,tzinfo=dt.timezone.utc)
SHA='a'*40
OLD=(T-dt.timedelta(hours=2)).isoformat()

def row(status='completed',age=3600):
    before=(T-dt.timedelta(seconds=age)).isoformat()
    return dict(status=status,created_at=before,updated_at=before,conclusion='success')

def state(date=OLD):
    return dict(version='V191',decision_id='D-test-V191',date=date)

def heartbeat(age=3600,**more):
    return dict(schema_version=1,request_id='hourly-test',
                requested_at_utc=(T-dt.timedelta(seconds=age)).isoformat(),**more)

def runs(watch_age=1800):
    return dict(engine=[row()],collect=[row()],watchdog=[row(age=watch_age)])

class WakeDecision(unittest.TestCase):
    def test_decision_is_conservative(self):
        for st,rr,h,expected in [
            (state(T.isoformat()),runs(),heartbeat(),'fresh_state'),
            (state(),dict(runs(),engine=[row('queued')]),heartbeat(),'workflow_active'),
            (state(),runs(899),heartbeat(),'recent_workflow'),
            (state(),runs(),heartbeat(2699),'shared_cooldown'),
            (state(),runs(4000),heartbeat(),'awaiting_watchdog'),
            (state(),runs(7200),heartbeat(5500,retry_of='old'),'retry_exhausted'),
        ]:
            with self.subTest(expected=expected):
                self.assertEqual(w.decision(st,rr,h,T),(expected,None))
        reason,packet=w.decision(state(),runs(),heartbeat(),T)
        self.assertEqual(reason,'wake_allowed')
        self.assertEqual(packet['observed_version'],'V191')
        self.assertNotIn('retry_of',packet)
        _,packet=w.decision(state(),runs(7200),heartbeat(5500),T)
        self.assertEqual(packet['retry_of'],'hourly-test')

    def test_attempt_and_no_replay(self):
        calls=[]
        def fake(path,raw=False,data=None):
            calls.append((path,data))
            if data is not None:
                self.assertEqual(path,'/contents/ops/heartbeat.json')
                self.assertEqual(data['sha'],SHA)
                self.assertEqual(data['branch'],'main')
                self.assertTrue(json.loads(base64.b64decode(data['content']))['request_id'].startswith('local-'))
                # ambiguous response after PUT: reserve already on disk
                raise RuntimeError('network failed')
            if not path:
                return dict(visibility='public',default_branch='main')
            if path=='/git/ref/heads/main':
                return dict(object=dict(sha=SHA))
            if path.startswith('/contents/state/'):
                return json.dumps(state())
            if path.startswith('/contents/config.json'):
                return json.dumps(C)
            if path.startswith('/actions/variables'):
                return dict(total_count=0,variables=[])
            if 'status=' in path:
                return dict(total_count=0)
            if '/runs?' in path:
                return dict(workflow_runs=[row(age=1800)])
            if '/actions/workflows/' in path:
                return dict(state='active')
            if path.startswith('/contents/ops/'):
                return dict(encoding='base64',sha=SHA,content=base64.b64encode(json.dumps(heartbeat()).encode()).decode())
            if path.startswith('/contents/data/journal'):
                return 'dummy'
            self.fail(path)
        with tempfile.TemporaryDirectory() as d,patch('local_wake.validate_ledger') as ledger:
            self.assertEqual(w.check(d,T,fake),'wake_check_unverified')
            ledger.assert_called_once()
            self.assertTrue((Path(d)/'wake-attempt.json').exists())
            n=len(calls)
            self.assertEqual(w.check(d,T+dt.timedelta(minutes=5),fake),'local_attempt_cooldown')
            self.assertEqual(len(calls),n)
            self.assertEqual(sum(data is not None for path,data in calls),1)

    def test_no_write_when_fresh(self):
        def fake(path,raw=False,data=None):
            self.assertIsNone(data)
            if path=='':
                return dict(visibility='public',default_branch='main')
            if path=='/git/ref/heads/main':
                return dict(object=dict(sha=SHA))
            if path.startswith('/contents/state/'):
                return json.dumps(state(T.isoformat()))
            self.fail(path)
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(w.check(d,T,fake),'fresh_state')
            self.assertFalse((Path(d)/'wake-attempt.json').exists())

    def test_ledger_disagreement_blocks(self):
        with patch('engine.audit') as audit:
            st=dict(state(),run_id='a',transactions=[])
            with self.assertRaises(ValueError):
                w.validate_ledger(st,json.dumps(dict(id=st['decision_id'],run_id='b')))
            audit.assert_called_once()
            w.validate_ledger(st,json.dumps(dict(id=st['decision_id'],run_id='a')))
            # A failed uncommitted attempt is compatible with intact state.
            w.validate_ledger(st,json.dumps(dict(id=st['decision_id'],run_id='a'))+'\n{"error":"x"}')

class ServiceTests(unittest.TestCase):
    def test_plist_only_local_and_explicit(self):
        p=s.plist('/opt/homebrew/bin/python3','/opt/homebrew/bin/gh',Path('/tmp/local data'),Path('/tmp/clone'))
        self.assertEqual(p['ProgramArguments'][0],'/opt/homebrew/bin/python3')
        self.assertIn('supervise',p['ProgramArguments'])
        self.assertIn('/tmp/local data',p['ProgramArguments'])
        self.assertIn('/opt/homebrew/bin',p['EnvironmentVariables']['PATH'])
        self.assertTrue(p['RunAtLoad'])
        self.assertEqual(p['KeepAlive'],{'SuccessfulExit':False})
        self.assertNotIn('UserName',p)

    def test_health_is_completed_cycle_not_pulse(self):
        with tempfile.TemporaryDirectory() as d:
            d=Path(d)
            self.assertIsNone(s.health_age(d,2,T.timestamp()))
            h=dict(schema='local-collector-health-v1',pid=2,completed_at_utc=T.isoformat())
            (d/'collector-health.json').write_text(json.dumps(h))
            self.assertEqual(s.health_age(d,2,T.timestamp()+10),10)
            self.assertIsNone(s.health_age(d,3,T.timestamp()+10))
            self.assertIsNone(s.health_age(d,2,T.timestamp()-1))

    @patch('local_minute.shutil.which',return_value=None)
    def test_missing_auth_is_nonfatal(self,_):
        self.assertFalse(m.auth_ready())
        h=m.service_health(dict(presence='waiting',markets={'BTC/EUR':{'signal':{}}}),False)
        self.assertEqual(h['auth'],'unavailable')
        self.assertEqual(h['focused_with_data'],1)

if __name__=='__main__':
    unittest.main()
