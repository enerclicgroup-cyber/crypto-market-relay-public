import re
import unittest
from unittest.mock import patch
from common import C
from workflows import render


class ScheduleTests(unittest.TestCase):
    def test_one_hour(self):
        body = render('engine')
        schedules = re.findall(r"cron: '([^']+)'", body)
        self.assertEqual(len(schedules), 1)
        expr = schedules[0]
        self.assertTrue(expr.endswith(' * * * *'))
        start, end, step = map(int,re.split('[-/]',expr.split()[0]))
        minutes = list(range(start,end+1,step))
        self.assertEqual(minutes,list(range(3,60,5)))
        self.assertIn(C['minute'],minutes)
        self.assertEqual(minutes[0]+60-minutes[-1],5)
        self.assertIn('github.event.schedule',body)

    def test_collect_success_wakes_single_main_engine(self):
        body=render('engine')
        self.assertIn('paths: [".github/workflows/engine.yml"]',body)
        self.assertNotIn('workflow_run:',body)
        collect=render('collect')
        self.assertIn('Wake engine after successful publication',collect)
        self.assertIn('from watchdog import wake_after_collect; wake_after_collect()',collect)
        self.assertGreater(collect.index('Wake engine after successful publication'),collect.index('git push origin'))
        self.assertNotIn('wake_after_collect',render('watchdog'))

    def test_heartbeat_wakes_only_watchdog(self):
        for name in ('engine','collect'):
            self.assertNotIn('ops/heartbeat.json',render(name).split('permissions:')[0])
        body=render('watchdog')
        self.assertIn('push:',body)
        self.assertIn('paths: ["ops/heartbeat.json"]',body)
        self.assertIn("github.ref_name == 'main'",body)

    def test_invalid_interval(self):
        for value in (0,1,7,61):
            with patch.dict(C,publicInterval=value):
                with self.assertRaises(ValueError):
                    render('engine')

    def test_public_only(self):
        for name in ('engine','collect','watchdog'):
            body = render(name)
            self.assertIn("github.event.repository.visibility == 'public'",body)
            self.assertIn("vars.RELAY_ENGINE_ENABLED != 'false'",body)
            self.assertIn("group: crypto-market-relay",body)
            self.assertIn("cancel-in-progress: false",body)


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        import watchdog
        from datetime import timedelta
        from common import stamp, C
        self.t = stamp(C["review_date"])-timedelta(hours=2)
        self.recover = watchdog.recover

    def fake_gh(self,engine=None,collect=None,active=True):
        import json
        def call(*args):
            if args[0]=='api':
                return 'active' if active else 'disabled_manually'
            if args[0]=='run':
                return json.dumps(engine or [] if args[3]=='engine.yml' else collect or [])
            return ''
        return call

    @patch('watchdog.gh')
    def test_idle_only(self,gh):
        gh.side_effect=self.fake_gh()
        self.assertEqual(self.recover(self.t,['moteur']),'engine')
        gh.assert_called_with('workflow','run','engine.yml','--ref','main')

    @patch('watchdog.gh')
    def test_stale_data_collect_then_engine_event(self,gh):
        gh.side_effect=self.fake_gh()
        self.assertEqual(self.recover(self.t,['moteur','data/scan.json']),'collect')
        gh.assert_called_with('workflow','run','collect.yml','--ref','main')

    @patch('watchdog.gh')
    def test_failed_collect_fallback(self,gh):
        from datetime import timedelta
        old=(self.t-timedelta(hours=2)).isoformat()
        gh.side_effect=self.fake_gh(collect=[dict(status='completed',createdAt=old,updatedAt=old,conclusion='failure')])
        self.assertEqual(self.recover(self.t,['moteur','data/scan.json']),'engine')

    @patch('watchdog.gh')
    def test_block_duplicate(self,gh):
        from datetime import timedelta
        old=(self.t-timedelta(hours=2)).isoformat()
        for status in ('queued','in_progress','completed'):
            run=dict(status=status,createdAt=old,updatedAt=self.t.isoformat())
            for which in ('engine','collect'):
                gh.reset_mock()
                gh.side_effect=self.fake_gh(**{which:[run]})
                self.assertFalse(self.recover(self.t,['moteur']))
                self.assertFalse(any(c.args[:2]==('workflow','run') for c in gh.call_args_list))

    @patch('watchdog.gh')
    def test_disabled_workflow_not_recovered(self,gh):
        gh.side_effect=self.fake_gh(active=False)
        self.assertFalse(self.recover(self.t,['moteur']))
        self.assertFalse(any(c.args[:2]==('workflow','run') for c in gh.call_args_list))

    @patch('watchdog.gh')
    def test_no_recovery(self,gh):
        from common import stamp, C
        self.assertFalse(self.recover(self.t,[]))
        self.assertFalse(self.recover(self.t,['comptabilité','moteur']))
        with patch('watchdog.END',stamp(C['review_date'])):
            self.assertFalse(self.recover(stamp(C['review_date']),['moteur']))
        gh.assert_not_called()

    @patch('watchdog.problems',return_value=[])
    @patch('watchdog.gh')
    def test_collect_dispatch_single_engine(self,gh,problems):
        from watchdog import wake_after_collect
        gh.side_effect=self.fake_gh()
        self.assertTrue(wake_after_collect(self.t))
        gh.assert_called_with('workflow','run','engine.yml','--ref','main')
        gh.reset_mock()
        gh.side_effect=self.fake_gh(engine=[dict(status='queued')])
        self.assertFalse(wake_after_collect(self.t))
        self.assertFalse(any(c.args[:2]==('workflow','run') for c in gh.call_args_list))

    @patch('watchdog.problems',return_value=['comptabilité'])
    @patch('watchdog.gh')
    def test_collect_no_dispatch_on_divergence(self,gh,problems):
        from watchdog import wake_after_collect
        self.assertFalse(wake_after_collect(self.t))
        gh.assert_not_called()
