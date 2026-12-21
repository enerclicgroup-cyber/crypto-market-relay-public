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
    s = None
    try:
        s = read(STATE)
        audit(s)
        if not isinstance(s.get('version'),str) or not s['version'].startswith('V') or not s['version'][1:].isdigit():
            raise ValueError('version')
        if not fresh(s,'date',t,C['heartbeat']):
            bad.append('moteur')
    except Exception:
        s = None
        bad.append('comptabilité')
    try:
        events = [json.loads(line) for line in previous('data/journal.jsonl').splitlines() if line.strip()]
        last = events[-1]
        if not fresh(last,'date',t,C['fresh']) or last.get('error'):
            bad.append('journal')
        # A failed attempt can add an error record without mutating state.
        # Compare the most recent committed decision, not an error record.
        if s and int(s['version'][1:])>=44:
            committed = next((e for e in reversed(events) if e.get('id')),None)
            if not committed or committed.get('id')!=s.get('decision_id') or committed.get('run_id')!=s.get('run_id'):
                bad.append('comptabilité')
            elif committed.get('operations') and committed['operations']!=s['transactions'][-len(committed['operations']):]:
                bad.append('comptabilité')
    except (ValueError,IndexError,AttributeError,TypeError,KeyError):
        bad.append('journal')
        if s and int(s['version'][1:])>=44:
            bad.append('comptabilité')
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


def recover(t,bad):
    """Single rescue, on main only; fresh state or explicit stops always win."""
    if t >= END or 'moteur' not in bad or 'comptabilité' in bad:
        return False
    runs_by_workflow = {}
    for workflow in ('engine','collect'):
        state = gh('api','repos/{owner}/{repo}/actions/workflows/'+workflow+'.yml','--jq','.state').strip()
        if state!='active':
            return False
        runs = json.loads(gh('run','list','--workflow',workflow+'.yml','--branch','main',
                             '--limit','50','--json','status,createdAt,updatedAt,conclusion'))
        runs_by_workflow[workflow] = runs
        for run in runs:
            if run['status'] != 'completed' or fresh(run,'createdAt',t,C['heartbeat']) or fresh(run,'updatedAt',t,C['heartbeat']):
                return False
    # Prefer a complete new collection when observations are stale. A
    # successful collect triggers the unique engine via workflow_run; if
    # collection has failed previously, the engine can refresh scan directly.
    target = 'engine'
    if any(path in bad for path in ('data/latest.json','data/scan.json')):
        recent = runs_by_workflow['collect']
        if not recent or recent[0].get('conclusion')=='success':
            target = 'collect'
    gh('workflow','run',target+'.yml','--ref','main')
    return target


if __name__=='__main__':
    now = datetime.now(UTC)
    bad = problems(now)
    print(json.dumps({'checked_at':now.isoformat(),'problems':bad}))
    try:
        target = recover(now,bad)
        print('Contrôle de secours demandé sur main : '+target if target else 'Aucun secours nécessaire ou autorisé')
    finally:
        # Issue/notification failure must not prevent the recovery check.
        sync(bad)
