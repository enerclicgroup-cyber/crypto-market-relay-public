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
        self.assertIn('workflows: ["relay-collect"]',body)
        self.assertIn('types: [completed]',body)
        self.assertIn('branches: [main]',body)
        self.assertIn("github.event.workflow_run.conclusion == 'success'",body)
        self.assertIn("github.event.workflow_run.head_repository.full_name == github.repository",body)
        self.assertIn("github.event.workflow_run.head_branch == 'main'",body)
        self.assertNotIn('workflow_run:',render('watchdog'))
        self.assertNotIn('workflow_run:',render('collect'))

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
        self.t = watchdog.END-timedelta(hours=2)
        self.recover = watchdog.recover

    @patch('watchdog.gh')
    def test_idle_only(self,gh):
        gh.return_value = '[]'
        self.assertTrue(self.recover(self.t,['moteur']))
        gh.assert_called_with('workflow','run','engine.yml','--ref','main')

    @patch('watchdog.gh')
    def test_block_duplicate(self,gh):
        import json
        for status in ('queued','in_progress','completed'):
            gh.return_value = json.dumps([dict(status=status,createdAt=self.t.isoformat())])
            self.assertFalse(self.recover(self.t,['moteur']))
        self.assertEqual(gh.call_count,3)

    @patch('watchdog.gh')
    def test_no_recovery(self,gh):
        from engine import END
        self.assertFalse(self.recover(self.t,[]))
        self.assertFalse(self.recover(self.t,['comptabilité','moteur']))
        self.assertFalse(self.recover(END,['moteur']))
        gh.assert_not_called()
