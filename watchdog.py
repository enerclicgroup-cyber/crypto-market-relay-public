"""One shared issue. gh uses only the ephemeral Actions token."""
from datetime import datetime
import json
import subprocess
from common import UTC,C,read
from engine import audit,STATE,END,fresh
from metrics import previous


def problems(t):
    if t>=END:
        return []
    bad = []
    for path in ('data/latest.json','data/scan.json'):
        try:
            packet = read(path)
            if not fresh(packet,'collected_end',t,C['fresh']):
                bad.append(path)
        except (ValueError,OSError):
            bad.append(path)
    try:
        s = read(STATE)
        audit(s)
        if not fresh(s,'date',t,C['heartbeat']):
            bad.append('moteur')
    except Exception:
        bad.append('comptabilité')
    try:
        last = json.loads(previous('data/journal.jsonl').splitlines()[-1])
        if not fresh(last,'date',t,C['fresh']) or last.get('error'):
            bad.append('journal')
    except (ValueError,IndexError,AttributeError):
        bad.append('journal')
    return bad


def gh(*args):
    return subprocess.check_output(['gh',*args],text=True)


def sync(bad):
    label = 'relay-stale'
    issues = json.loads(gh('issue','list','--state','open','--label',label,'--json','number'))
    if bad and not issues:
        gh('label','create',label,'--force','--color','D93F0B')
        gh('issue','create','--label',label,'--title',label,'--body',', '.join(bad))
    if not bad:
        for i in issues:
            gh('issue','close',str(i['number']))


if __name__=='__main__':
    sync(problems(datetime.now(UTC)))
