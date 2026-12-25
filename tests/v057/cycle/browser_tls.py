"""Actual private control service and HTTP routing, no Spark or user credentials."""
import os,runpy,tempfile,threading,hashlib
from pathlib import Path
from ipaddress import ip_network
from cryptography.hazmat.primitives import hashes
from dataflow_manager.main import app
from dataflow_manager.execution.spark import profiles,identity
from dataflow_manager.security.network_policy import NetworkPolicy,NetworkTarget
here=Path(__file__).resolve().parent
helpers=runpy.run_path(str(here.parent/'test_spark.py'))
cert=helpers['certificate']
jar=here/'dfm.jar'
os.umask(0o077)
with tempfile.TemporaryDirectory(dir=here) as work:
    root=Path(work)
    ca=cert(root,'ca')
    cert(root,'server',ca)
    client,_=cert(root,'client',ca)
    config=root/'demo.toml'
    config.write_text(f'''[clusters.demo]
host="127.0.0.1"
port=8443
revision=1
artifact="{hashlib.sha256(jar.read_bytes()).hexdigest()}"
ca="{root}/ca.pem"
certificate="{root}/client.pem"
key="{root}/client.key"
''')
    os.environ['DATAFLOW_SPARK_PROFILES']=str(config)
    os.environ['DFM_BROWSER_TLS']='1'
    app.state._dfm_check_policy=NetworkPolicy((NetworkTarget('127.0.0.1',frozenset({8443}),(ip_network('127.0.0.1/32'),)),))
    registry=helpers['Registry'](root)
    with helpers['gateway']['service'](('127.0.0.1',8443),identity('demo',profiles()['demo']),registry,
            root/'server.pem',root/'server.key',root/'ca.pem',client.fingerprint(hashes.SHA256()).hex(),jar) as gateway:
        worker=threading.Thread(target=gateway.serve_forever)
        worker.start()
        try:
            runpy.run_path(str(here.parent/'browser.py'))
        finally:
            gateway.shutdown()
            worker.join()
            registry.db.close()
