"""One owned execution process. Secrets only via anonymous stdin; no raw errors."""
import argparse
import json
import os
from pathlib import Path
import resource
import signal
import sys
from uuid import UUID
from dataflow_manager.connectors.worker import bounded_json
from dataflow_manager.security.resource_limits import peak_rss_bytes


def main():
    # Driver diagnostics may embed remote row fragments or request bodies.
    # Only the closed stdout event protocol leaves this owned worker.
    import logging
    logging.disable(logging.CRITICAL)
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    signal.signal(signal.SIGALRM,signal.SIG_DFL)
    signal.setitimer(signal.ITIMER_REAL,30)
    parser=argparse.ArgumentParser();parser.add_argument('--run',required=True);parser.add_argument('--nonce',required=True)
    args=parser.parse_args()
    control=None
    def send(value):
        data=bounded_json(value,65535,allow_nan=False)
        if value['type']=='done':
            # Diagnostics must not displace a valid outcome at the IPC limit.
            peak=peak_rss_bytes()
            if peak:
                try:data=bounded_json({**value,'peak_rss_bytes':peak},65535,allow_nan=False)
                except ValueError:pass
        sys.stdout.buffer.write(data+b'\n');sys.stdout.buffer.flush()
    try:
        for value in (args.run,args.nonce):
            parsed=UUID(value)
            if parsed.version!=4 or str(parsed)!=value:raise ValueError
        directory=Path.cwd()
        if directory.is_symlink() or directory.stat().st_mode&0o077:raise ValueError
        os.environ['HOME']=str(directory)
        fd=os.open('owner.json',os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'w') as stream:json.dump({'pid':os.getpid(),'run_id':args.run,'nonce':args.nonce},stream)
        raw=sys.stdin.buffer.readline(8*1024**2+1)
        if len(raw)>8*1024**2 or not raw.endswith(b'\n'):raise ValueError
        payload=json.loads(raw);del raw
        expected={'mode','sources','specification','readiness','fernet_key','policy','ca_file','service_guard','run_id','worker_nonce'}
        if 'distributed' in payload['specification'] and payload['mode']=='execute':
            expected.add('spark_profile')
        if set(payload)!=expected or payload['run_id']!=args.run or payload['worker_nonce']!=args.nonce or payload['mode'] not in ('prepare','execute'):raise ValueError
        from .domain import Limits,ExecutionError
        limits=Limits.parse(payload['specification']['physical_plan']['limits'])
        if payload['mode']=='prepare':
            values=limits.json();values['deadline_seconds']=min(60,limits.deadline_seconds);limits=Limits.parse(values)
        signal.setitimer(signal.ITIMER_REAL,limits.deadline_seconds+5)
        resource.setrlimit(resource.RLIMIT_CPU,(limits.deadline_seconds*limits.threads+5,limits.deadline_seconds*limits.threads+5))
        resource.setrlimit(resource.RLIMIT_NOFILE,(128,128))
        resource.setrlimit(resource.RLIMIT_FSIZE,(limits.disk_mb*1024**2,limits.disk_mb*1024**2))
        if sys.platform!='darwin':resource.setrlimit(resource.RLIMIT_AS,(limits.rss_mb*2*1024**2,limits.rss_mb*2*1024**2))
        def command():
            # The daemon reader must never hold BufferedReader's lock during
            # interpreter shutdown. Commands arrive after the initial payload;
            # raw FileIO has no interpreter-finalization buffered-lock hazard.
            line=sys.stdin.buffer.raw.readline(4097)
            if not line:return None
            if len(line)>4096:raise ValueError
            value=json.loads(line)
            if type(value) is not dict or set(value)-{'command','node_id'}:raise ValueError
            return value
        from .control import Control
        from .runtime import probe,execute
        from .external import driver_error
        import psycopg
        control=Control(limits,directory,send,command)
        send({'type':'boot','pid':os.getpid()})
        if payload['mode']=='prepare':
            try:result={'state':'READY','readiness':probe(payload,control),'metrics':{},'outcomes':[]}
            except ExecutionError as error:result={'state':'CANCELLED' if error.code=='cancelled' else 'FAILED','error_code':error.code,'metrics':{},'outcomes':[]}
            except psycopg.Error as error:result={'state':'FAILED','error_code':driver_error(error),'metrics':{},'outcomes':[]}
        elif 'distributed' in payload['specification']:
            from .distributed import worker_exchange
            result=execute(payload,control,exchange=worker_exchange(payload,control))
        else:result=execute(payload,control)
        del payload
    except Exception:
        result={'state':'FAILED','error_code':'execution_failed','metrics':{},'outcomes':[]}
    finally:
        if control is not None:
            try:control.close()
            except Exception:result={'state':'IN_DOUBT','error_code':'cleanup_failed','metrics':{},'outcomes':[]}
    if result['state']=='READY' and peak_rss_bytes()>limits.rss_mb*1024**2:
        result={'state':'FAILED','error_code':'memory_limit','metrics':{},'outcomes':[]}
    try:send({'type':'done',**result})
    except Exception:pass


if __name__=='__main__':main()
