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
