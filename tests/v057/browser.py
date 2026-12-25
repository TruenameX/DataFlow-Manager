"""Loopback HTTP, actual app and static bundle, no service DB or controller."""
import json, socket, subprocess, threading, time
from pathlib import Path
import uvicorn
from dataflow_manager.main import app

with socket.socket() as sock:
    sock.bind(('127.0.0.1',0))
    url='http://127.0.0.1:'+str(sock.getsockname()[1])
    server=uvicorn.Server(uvicorn.Config(app,lifespan='off',log_level='critical',access_log=False))
    thread=threading.Thread(target=server.run,kwargs={'sockets':[sock]})
    thread.start()
    try:
        for i in range(100):
            if server.started:break
            time.sleep(.05)
        assert server.started
        raw=subprocess.check_output(['node_modules/node/bin/node','scripts/backend-browser.mjs',url],cwd='frontend',timeout=90)
        result=json.loads(raw)
        assert len(result)==6
    finally:
        server.should_exit=True
        thread.join(10)
        assert not thread.is_alive()
Path('tests/v057/browser.json').write_text(json.dumps(dict(settings=result,lifespan=False,cleanup=True),indent=2)+'\n')
