"""Opt-in macOS user LaunchAgent for the existing research collector.
Install/status/uninstall are local commands; no system privileges or real trades.
"""
import argparse
import datetime as dt
import fcntl
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import plistlib
import shutil
import signal
import subprocess
import sys
import time

from local_minute import DEFAULT_DIR, DEADLINE
from common import publish, dump
import collector_presence
import local_wake

LABEL = 'com.marketminute.research'
ROOT = Path(__file__).resolve().parent
LIMIT = 720
CHECK_INTERVAL = 300


def lock_free(directory):
    directory.mkdir(parents=True,exist_ok=True)
    with (directory/'collector.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX|fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            return False


def plist(python, gh, directory, root=ROOT):
    # launchd does not inherit the shell's Homebrew/Python PATH.
    path = os.pathsep.join(dict.fromkeys([str(Path(python).parent),str(Path(gh).parent),
                                         '/opt/homebrew/bin','/usr/local/bin','/usr/bin','/bin','/usr/sbin','/sbin']))
    return dict(Label=LABEL,
                ProgramArguments=[str(python),'-u','-B',
                                  str(root/'local_service.py'),'supervise','--directory',str(directory)],
                WorkingDirectory=str(root),RunAtLoad=True,
                KeepAlive={'SuccessfulExit':False},ThrottleInterval=60,
                ProcessType='Background',
                EnvironmentVariables={'PATH':path,'GH_PROMPT_DISABLED':'1'})


def health_age(directory, pid, now):
    try:
        data=json.loads((directory/'collector-health.json').read_text())
        if data['schema']!='local-collector-health-v1' or data['pid']!=pid:
            return None
        age=now-collector_presence.timestamp(data['completed_at_utc'])
        return age if age>=0 else None
    except (OSError,ValueError,TypeError,KeyError):
        return None


def logger_for(directory):
    log=logging.getLogger('marketminute-service')
    log.setLevel(logging.INFO)
    if not log.handlers:
        handler=RotatingFileHandler(directory/'service.log',maxBytes=1_000_000,backupCount=2)
        handler.setFormatter(logging.Formatter('%(asctime)s %(message)s'))
        log.addHandler(handler)
    return log


def supervise(directory):
    directory.mkdir(parents=True,exist_ok=True)
    log=logger_for(directory)
    with (directory/'supervisor.lock').open('a') as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            log.error('Another supervisor is running')
            return 1
        if not lock_free(directory):
            log.error('Collector already active; stop the old manual session before using service')
            return 1
        if time.time()>=DEADLINE:
            return 0
        # Child is the only collector, using the existing database and lock.
        child=subprocess.Popen([sys.executable,'-u','-B',str(ROOT/'local_minute.py'),
                                '--loop','--publish','--service-mode','--directory',str(directory)],
                               cwd=ROOT,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        # Prevent idle sleep only while this collector actually runs; no
        # power-setting changes and no prevention of lid-close/system sleep.
        try:
            awake=subprocess.Popen(['/usr/bin/caffeinate','-i','-w',str(child.pid)],
                                   stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        except OSError:
            child.terminate()
            child.wait(timeout=20)
            log.error('Could not start caffeinate')
            return 1
        launched=time.monotonic()
        last_wake=-float('inf')
        stopping=False
        def stop(signum,frame):
            nonlocal stopping
            stopping=True
        signal.signal(signal.SIGTERM,stop)
        signal.signal(signal.SIGINT,stop)
        log.info('Collector started')
        try:
            while not stopping and time.time()<DEADLINE:
                rc=child.poll()
                if rc is not None:
                    log.error('Unexpected collector exit: %s',rc)
                    return 1
                age=health_age(directory,child.pid,time.time())
                if (age is None and time.monotonic()-launched>LIMIT) or (age is not None and age>LIMIT):
                    log.error('No completed cycle for 12 minutes: restart requested')
                    return 1
                if time.monotonic()-last_wake>=CHECK_INTERVAL:
                    last_wake=time.monotonic()
                    result=local_wake.check(directory)
                    log.info('Cloud watchdog check: %s',result)
                    publish({directory/'watchdog-health.json':dump({
                        'checked_at_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'status':result})})
                time.sleep(5)
            return 0
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=5)
            if awake.poll() is None:
                awake.terminate()
                awake.wait(timeout=5)
            log.info('Collector stopped (an unconfirmed stop expires server-side)')


def launchctl(*args, check=True):
    return subprocess.run(['/bin/launchctl',*args],check=check,
                          text=True,capture_output=True,timeout=30)


def service_domain():
    return 'gui/'+str(os.getuid())


def agent_path():
    return Path.home()/'Library'/'LaunchAgents'/(LABEL+'.plist')


def install(directory):
    if sys.version_info<(3,11):
        raise RuntimeError('Python 3.11+ required')
    if not shutil.which('gh'):
        raise RuntimeError('GitHub CLI (gh) absent')
    if not lock_free(directory):
        raise RuntimeError('Stop the previous collector first (Ctrl-C or uninstall)')
    dest=agent_path()
    if dest.exists() or launchctl('print',service_domain()+'/'+LABEL,check=False).returncode==0:
        raise RuntimeError('Service already configured; uninstall first for a deliberate update')
    dest.parent.mkdir(parents=True,exist_ok=True)
    with dest.open('xb') as f:
        plistlib.dump(plist(sys.executable,shutil.which('gh'),directory),f)
    try:
        launchctl('bootstrap',service_domain(),str(dest))
    except (OSError,subprocess.SubprocessError):
        # Do not silently leave a configured agent after failed bootstrap.
        launchctl('bootout',service_domain()+'/'+LABEL,check=False)
        dest.unlink(missing_ok=True)
        raise
    print('Service installed; run status after its first completed cycle.')


def uninstall():
    dest=agent_path()
    if launchctl('print',service_domain()+'/'+LABEL,check=False).returncode==0:
        launchctl('bootout',service_domain()+'/'+LABEL)
    dest.unlink(missing_ok=True)
    print('Service removed; SQLite history preserved; cloud remains independent.')


def status(directory):
    result={'agent_loaded':launchctl('print',service_domain()+'/'+LABEL,check=False).returncode==0,
            'collector_lock_held':not lock_free(directory)}
    for filename,key in [('collector-health.json','last_local_cycle'),('watchdog-health.json','last_watchdog_check')]:
        try:
            result[key]=json.loads((directory/filename).read_text())
        except (OSError,ValueError):
            result[key]=None
    try:
        issue=local_wake.api('/issues/'+str(collector_presence.ISSUE))
        result['live_presence']=collector_presence.classify(issue,time.time())
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError):
        result['live_presence']={'mode':'cloud_only','reason':'presence_unverified'}
    print(json.dumps(result,ensure_ascii=False,indent=2))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['install','uninstall','status','supervise'])
    parser.add_argument('--directory',type=Path,default=DEFAULT_DIR)
    args=parser.parse_args()
    if sys.platform!='darwin':
        parser.error('This service must run on your Mac, not on a cloud runner')
    directory=args.directory.expanduser().resolve()
    try:
        if args.action=='supervise':
            return supervise(directory)
        if args.action=='install':
            install(directory)
        elif args.action=='uninstall':
            uninstall()
        else:
            status(directory)
    except (OSError,RuntimeError,subprocess.SubprocessError) as exc:
        # CLI output may contain local paths; never publish it.
        print('Local service:',type(exc).__name__,str(exc) if isinstance(exc,RuntimeError) else 'command failed',file=sys.stderr)
        return 1
    return 0


if __name__=='__main__':
    raise SystemExit(main())
