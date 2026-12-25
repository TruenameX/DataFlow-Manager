"""Reproduce the two physical ENOSPC checks without constructing a cluster."""
from stand import Stand,os,uuid
from quota import quota
from durable import pressure

if __name__=='__main__':
    os.umask(0o077)
    s=Stand(uuid.uuid4().hex)
    s.begin()
    try:
        with quota(s) as area:pressure(s,area)
    finally:
        s.cleanup()
        s.save(cleanup=True)
