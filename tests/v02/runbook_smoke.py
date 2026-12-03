"""Exercise documented production/dev commands on owned loopback listeners."""
import http.client
import json
import os
from pathlib import Path
import socket
import signal
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[2]

def get(port,path):
    c=http.client.HTTPConnection('127.0.0.1',port,timeout=2)
    try:
        c.request('GET',path);r=c.getresponse();return r.status,r.read(),dict(r.getheaders())
    finally:c.close()

def wait(process,port):
    deadline=time.monotonic()+15
    while time.monotonic()<deadline:
        if process.poll() is not None:raise RuntimeError('OWNED_SERVER_EXIT')
        try:
            if get(port,'/health')[0]==200:return
        except OSError:pass
        time.sleep(.1)
    raise RuntimeError('OWNED_SERVER_START_TIMEOUT')

def main():
    env={k:v for k,v in os.environ.items() if not k.startswith(('PG','DFM_','DATAFLOW_'))}
    api=vite=sock=None
    evidence={}
    try:
        sock=socket.socket();sock.bind(('127.0.0.1',8000));sock.close();sock=None
        api=subprocess.Popen(['uv','--cache-dir','.uv-cache','run','uvicorn','dataflow_manager.main:app','--host','127.0.0.1','--port','8000','--log-level','critical'],cwd=ROOT,env=env,start_new_session=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        wait(api,8000)
        for path in ['/','/sources','/settings','/sources/new']:
            code,body,headers=get(8000,path);assert code==200 and b'DataOps Console' in body
        assert get(8000,'/assets/missing.js')[0]==404
        assert get(8000,'/api/unknown')[0]==404
        assert get(8000,'/api/v1/sources')[0]==503
        evidence['production_command']='PASS: uvicorn loopback8000, packaged SPA, reserved routes, API503 without config'
        vite=subprocess.Popen(['npm','run','dev'],cwd=ROOT/'frontend',env=env,start_new_session=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        wait(vite,5173)
        assert b'/src/app/main.tsx' in get(5173,'/')[1]
        # Browser-like same-origin request is preserved through the Vite proxy.
        c=http.client.HTTPConnection('127.0.0.1',5173,timeout=3)
        c.request('GET','/health',headers={'Origin':'http://127.0.0.1:5173','Sec-Fetch-Site':'same-origin'})
        r=c.getresponse();assert r.status==200 and json.loads(r.read())=={'status':'ok'};c.close()
        evidence['development_command']='PASS: npm run dev loopback5173, actual proxy health with Origin/Fetch Metadata'
    finally:
        if sock is not None:sock.close()
        # npm owns a Vite child; use an isolated process group for deterministic cleanup.
        for process in [vite,api]:
            if process is not None and process.poll() is None:
                assert os.getpgid(process.pid)==process.pid
                os.killpg(process.pid,signal.SIGTERM)
                try:process.wait(timeout=8)
                except subprocess.TimeoutExpired:os.killpg(process.pid,signal.SIGKILL);process.wait(timeout=3)
    (ROOT/'tests/v02/runbook.json').write_text(json.dumps(evidence,indent=2)+'\n')
    print('PASS production/dev runbook smoke')

if __name__=='__main__':main()
