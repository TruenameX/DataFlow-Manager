"""Installed wheel only. Synthetic loopback session, no server or browser secret dumps."""
import asyncio
import json
import os
from pathlib import Path
import socket
import subprocess
from urllib.request import urlopen
from postgres import HERE

ROOT=HERE.parents[1]
PYTHON=ROOT/'.release_install_verify/v054env/bin/python'


async def serve(h,browser,inputs,demo_id=None):
    key=h.dir/'fernet_key'
    key.write_text(h.key)
    policy=h.dir/'policy.toml'
    policy.write_text('version=1\n[[targets]]\nhost="127.0.0.1"\nports='+json.dumps(sorted(set(h.ports)))+'\ncidrs=["127.0.0.1/32"]\n')
    env=dict(h.pg18.env(),PATH=os.defpath,PYTHONUTF8='1',DATAFLOW_FERNET_KEY_FILE=str(key),
        DATAFLOW_NETWORK_POLICY=str(policy),DATAFLOW_SOURCE_CA=str(h.ca),DATAFLOW_EXECUTION_ENABLED='true',
        DATAFLOW_EXECUTION_ROOT=str(h.dir/'worker'),DATAFLOW_FILE_ROOTS=os.environ['DATAFLOW_FILE_ROOTS'],
        DATAFLOW_REMOTE_PROFILES=json.dumps(h.profiles))
    with socket.socket() as listener:
        listener.bind(('127.0.0.1',0))
        listener.listen(16)
        base='http://127.0.0.1:'+str(listener.getsockname()[1])
        server=subprocess.Popen([str(PYTHON),'-I','-m','uvicorn','dataflow_manager.main:app','--fd',str(listener.fileno()),
            '--log-level','warning'],pass_fds=(listener.fileno(),),env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            if server.poll() is not None:raise RuntimeError('api')
            try:
                with urlopen(base+'/api/v1/execution/capabilities',timeout=1) as response:
                    if json.load(response)['enabled']:break
            except OSError:pass
            await asyncio.sleep(.25)
        else:raise RuntimeError('timeout')
        print('Synthetic preview',base,flush=True)
        if not browser:
            while server.poll() is None:await asyncio.sleep(2)
        else:
            frontend=ROOT/'frontend'
            env=dict(os.environ,DFM_SYNTHETIC_PREVIEW='v054',DFM_E2E_URL=base,DFM_TEST_ROOT='demo',
                DFM_TEST_PIPELINE=str(demo_id or h.pipeline_ids[1]),PLAYWRIGHT_BROWSERS_PATH=str(frontend/'.browsers'))
            payload=None
            if len(inputs)==3:
                env['DFM_REMOTE_E2E']='1'
                payload=json.dumps(inputs).encode()
            with (h.dir/'browser.log').open('wb') as log:
                subprocess.run(['node_modules/.bin/node','scripts/storage-browser.mjs'],cwd=frontend,env=env,
                    input=payload,stdout=log,stderr=log,timeout=240,check=True)
    finally:
        if server.poll() is None:server.terminate()
        server.wait(timeout=20)
