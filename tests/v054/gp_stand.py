"""Reuse only the v053 bootstrap implementation. Never load its resource registry."""
import sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.append(str(HERE.parent/"v053"))
import greenplum_stand as gp

gp.PRIVATE = HERE/".private"/"gp"
gp.REF = HERE/"gp-reference.json"
_docker = gp.docker

def isolated(*args, **kwargs):
    args = [v.replace("dfm_v053_", "dfm_v054_") for v in args]
    return _docker(*args, **kwargs)

gp.docker = isolated

if __name__=="__main__":
    try:
        gp.create()
    except Exception as exc:
        print(type(exc).__name__, "bootstrap failed")
        sys.exit(1)
