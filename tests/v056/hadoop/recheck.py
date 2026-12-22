"""Re-use the pinned 0.5.5 live harness with new journals. No historical journals are read."""
from pathlib import Path
import hashlib,json,sys
here=Path(__file__).resolve().parent
repo=here.parents[2]
pins=json.loads((repo/'tests/v055/integrity.json').read_bytes())['harness']
def code(name):
    key='tests/v055/'+name
    data=(repo/key).read_bytes()
    assert hashlib.sha256(data).hexdigest()==pins[key]
    return data.decode()

if __name__=='__main__':
    source=code('live.py')
    scenarios=code('stand/scenarios.py')
    source=source.replace("journal=HERE/'stand'/", "journal=OUT/").replace("(HERE/'stand/scenarios.py').read_text()","SCENARIOS")
    source=source.replace("H055","H056").replace('dfm-h055-','dfm-h056-')
    exec(compile(source,'hdfs-stand','exec'),dict(__file__=str(repo/'tests/v055/live.py'),
         __name__='__main__',OUT=here,SCENARIOS=scenarios))
    report=code('stand/report.py').replace('HERE.parents[2]', 'HERE.parents[2]').replace(
        "HERE.parent/'live-results.json'", "HERE/'results.json'")
    exec(compile(report,'hdfs-report','exec'),dict(__file__=str(here/'report.py'),__name__='__main__'))
