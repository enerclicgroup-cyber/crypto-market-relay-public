import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import code_review as r


class ReviewTests(unittest.TestCase):
    def test_protected_state_including_deleted(self):
        found=r.review([('D','state/portfolio.json'),('D','data/journal.jsonl')])
        self.assertEqual([x[0] for x in found],['erreur','erreur'])

    def test_static_detection(self):
        errors=r.python_issues('x.py','eval("1")\nrun("hello", shell=True)\n')
        self.assertEqual(len(errors),2)
        self.assertEqual(r.python_issues('x.py','x = ' )[0][0],'erreur')
        self.assertEqual(r.python_issues('x.py','x = 1'),[])

    def test_no_secret_value_in_report(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            token='gh'+'p_'+'a'*36
            (root/'x.py').write_text('token = '+repr(token))
            issues=r.review([('A','x.py')],root)
            self.assertEqual(issues[0][0],'erreur')
            self.assertNotIn(token,str(issues))

    def test_changed_parse_and_invalid_base(self):
        with patch('code_review.subprocess.check_output',return_value=b'M\0a.py\0A\0b.py\0'):
            self.assertEqual(r.changed('a'*40),[('M','a.py'),('A','b.py')])
        with self.assertRaises(ValueError):
            r.changed('--bad')

    def test_critical_warning_no_auto_patch(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            p=root/'config.json'
            p.write_text('{}')
            report=r.review([('M','config.json')],root)
            self.assertEqual(report[0][0],'attention')
            self.assertEqual(p.read_text(),'{}')


if __name__=='__main__': unittest.main()
