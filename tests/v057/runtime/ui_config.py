"""Read the pinned Standalone implementation's UI bind setting, offline."""
from stand import *
os.umask(0o077)
s=Stand(uuid.uuid4().hex)
s.begin()
try:
    cid=s.create('probe',"""set -o pipefail
export HOME=/tmp
javap -J-Xmx48m -classpath '/opt/spark/jars/*' -p -c org.apache.spark.ui.WebUI | grep -iE 'bind|0.0.0.0|localhost|SPARK_|startJetty'""")
    config=docker('start','-a',cid)
    print(config)
    s.save(ui=config)
finally:
    s.cleanup()
    s.save(cleanup=True)
