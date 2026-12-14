"""Stop only the two v054 servers after matching identifiers and labels."""
from gp_stand import gp
from postgres import Stand
import json

if __name__=="__main__":
    evidence=json.loads((gp.REF.parent/"gp-storage-results.json").read_text())
    state,_=gp.load()
    assert state["run_id"]==evidence["greenplum"]
    pg=Stand(evidence["stand"])
    gp.docker("stop","--time","90",state["container_id"])
    gp.docker("stop",pg.state["container"])
    print("Stopped two verified v054 ETL fixture containers")
