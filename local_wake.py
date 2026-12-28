"""Optional Mac-side fallback: write ONLY the existing nonfinancial wake signal.
No trade, no direct workflow dispatch, no model API. All checks fail closed.
"""
import base64
import datetime as dt
import json
import re
import subprocess
import time
from pathlib import Path
import os

from common import C, publish, dump, stamp
from collector_presence import REPO

WORKFLOWS = ('engine', 'collect', 'watchdog')
STALE, COOLDOWN, RETRY = 900, 2700, 5400
PATH = 'ops/heartbeat.json'
REASON = 'hourly_watchdog_wakeup'  # same shared protocol, including cooldown


def api(path, *, raw=False, data=None):
    cmd = ['gh', 'api', '--hostname', 'github.com',
           '--method', 'PUT' if data is not None else 'GET',
           f'repos/{REPO}'+path]
    if raw:
        cmd += ['-H', 'Accept: application/vnd.github.raw+json']
    if data is not None:
        cmd += ['--input', '-']
    out = subprocess.run(cmd, input=json.dumps(data) if data is not None else None,
                         capture_output=True, text=True, timeout=15,
                         env={**os.environ, 'GH_PROMPT_DISABLED': '1'})
    if out.returncode:
        raise RuntimeError('GitHub API unavailable or refused')
    return out.stdout if raw else json.loads(out.stdout)


def age(value, now):
    seconds = (now-stamp(value)).total_seconds()
    if not 0 <= seconds:
        raise ValueError('future timestamp')
    return seconds


def validate_ledger(state, journal):
    from engine import audit
    audit(state)
    if not re.fullmatch(r'V\d+', state['version']):
        raise ValueError('invalid version')
    records = [json.loads(line) for line in journal.splitlines() if line.strip()]
    current = next((e for e in reversed(records) if e.get('id')), None)
    if (not records or not current
        or current['id'] != state['decision_id']
        or current['run_id'] != state['run_id']):
        raise ValueError('journal mismatch')
    ops = current.get('operations', [])
    if ops and ops != state['transactions'][-len(ops):]:
        raise ValueError('operation mismatch')


def decision(state, runs, heartbeat, now):
    """Pure decision; runs must include latest executions for each workflow."""
    if age(state['date'], now) <= STALE:
        return 'fresh_state', None
    if any(r['status'] != 'completed' for rows in runs.values() for r in rows):
        return 'workflow_active', None
    if any(age(r[k], now) <= STALE for rows in runs.values()
           for r in rows for k in ('created_at', 'updated_at')):
        return 'recent_workflow', None
    # No rescue if the previous signal's delivery is ambiguous until its
    # shared cooldown expires. One retry at most, including signals by ChatGPT.
    if heartbeat['schema_version'] != 1 or not heartbeat['request_id']:
        raise ValueError('invalid wake packet')
    previous_age = age(heartbeat['requested_at_utc'], now)
    if previous_age < COOLDOWN:
        return 'shared_cooldown', None
    observed = any(stamp(r['created_at']) >= stamp(heartbeat['requested_at_utc'])
                   for r in runs['watchdog'])
    retry_of = None
    if not observed:
        if heartbeat.get('retry_of'):
            return 'retry_exhausted', None
        if previous_age < RETRY:
            return 'awaiting_watchdog', None
        retry_of = heartbeat['request_id']
    requested = now.isoformat().replace('+00:00', 'Z')
    packet = dict(schema_version=1, requested_at_utc=requested,
                  request_id=f'local-{requested}-{state["version"]}',
                  observed_version=state['version'],
                  observed_decision_id=state['decision_id'], reason=REASON)
    if retry_of:
        packet['retry_of'] = retry_of
    return 'wake_allowed', packet


def check(directory, now=None, request=api):
    """At most one attempt per shared cooldown, even if response is lost."""
    now = now or dt.datetime.now(dt.timezone.utc)
    attempt = Path(directory)/'wake-attempt.json'
    try:
        if attempt.exists() and age(json.loads(attempt.read_text())['at'], now) < COOLDOWN:
            return 'local_attempt_cooldown'
        # Public state read first; cheap normal case.
        repo = request('')
        if repo['visibility'] != 'public' or repo['default_branch'] != 'main' or repo.get('archived') or repo.get('disabled'):
            return 'repo_not_eligible'
        ref = request('/git/ref/heads/main')['object']['sha']
        if not re.fullmatch(r'[0-9a-f]{40}', ref):
            return 'unverified_ref'
        state = json.loads(request('/contents/state/portfolio.json?ref='+ref, raw=True))
        if age(state['date'], now) <= STALE:
            return 'fresh_state'
        remote = json.loads(request('/contents/config.json?ref='+ref, raw=True))
        if remote != C:
            return 'local_code_config_outdated'
        if C['deadline'] and now >= stamp(C['deadline']):
            return 'deadline'
        variables = request('/actions/variables?per_page=100')
        if variables['total_count'] > len(variables['variables']):
            return 'variable_check_incomplete'
        if any(v['name'] == 'RELAY_ENGINE_ENABLED' and v['value'].lower() == 'false'
               for v in variables['variables']):
            return 'explicit_stop'
        runs = {}
        for workflow in WORKFLOWS:
            endpoint = '/actions/workflows/'+workflow+'.yml'
            if request(endpoint)['state'] != 'active':
                return 'workflow_disabled'
            rows = request(endpoint+'/runs?branch=main&per_page=50')['workflow_runs']
            if not isinstance(rows, list) or not rows:
                return 'runs_unverified'
            runs[workflow] = rows
            if any(r['status'] != 'completed' for r in rows):
                return 'workflow_active'
            if any(age(r[k], now) <= STALE for r in rows for k in ('created_at','updated_at')):
                return 'recent_workflow'
            # Query nonterminal statuses separately; an old queued job may
            # otherwise be outside the first page.
            for status in ('queued','in_progress','requested','waiting','pending'):
                if request(endpoint+'/runs?branch=main&per_page=1&status='+status)['total_count']:
                    return 'workflow_active'
        h = request('/contents/'+PATH+'?ref='+ref)
        if h['encoding'] != 'base64' or not re.fullmatch(r'[0-9a-f]{40}', h['sha']):
            return 'wake_packet_unverified'
        heartbeat = json.loads(base64.b64decode(h['content']))
        reason, packet = decision(state,runs,heartbeat,now)
        if packet is None:
            return reason
        validate_ledger(state,request('/contents/data/journal.jsonl?ref='+ref,raw=True))
        # Verify the branch still points to this exact verified snapshot.
        if request('/git/ref/heads/main')['object']['sha'] != ref:
            return 'state_changed'
        # Reserve before network mutation; never retry an uncertain PUT.
        publish({attempt:dump({'at':now.isoformat(),'request_id':packet['request_id']})})
        # Use the actual write time in the packet, not the initial poll time.
        packet['requested_at_utc'] = dt.datetime.now(dt.timezone.utc).isoformat()
        result = request('/contents/'+PATH,data=dict(
            message='Wake watchdog — verified stale state',
            content=base64.b64encode(dump(packet).encode()).decode(),
            sha=h['sha'], branch='main'))
        if not result.get('commit',{}).get('sha'):
            return 'wake_unconfirmed'
        return 'wake_committed_not_execution'
    except (OSError,ValueError,TypeError,KeyError,IndexError,RuntimeError,subprocess.TimeoutExpired):
        return 'wake_check_unverified'
