"""Manage only user-selected, label-checked v054 HDFS and SFTP fixtures."""
from argparse import ArgumentParser
import json
import re
import sys
from uuid import uuid4

from remote_stand import BASE, IMAGES, SIDE, docker


def checked(container, label, image):
    if not re.fullmatch("[0-9a-f]{64}", container):
        raise ValueError("invalid container")
    actual=docker("inspect","--format",'{{.Id}} {{index .Config.Labels "dfm.v054"}} {{.Config.Image}}',container)
    identity, owner, ref=actual.split()
    if identity!=container or owner!=label:
        raise ValueError("unknown resource")
    if ref!=image:
        # Initial preview used the exact same pinned sidecar image via its tag.
        if not (image==SIDE and ref=="python:3.12-alpine"
                and docker("inspect","--format","{{.Image}}",container)
                    == docker("image","inspect","--format","{{.Id}}",SIDE)):
            raise ValueError("unexpected image")


def running(identifier):
    return docker("inspect","--format","{{.State.Running}}",identifier)=="true"


def manage(action, uid):
    if not re.fullmatch("[0-9a-f]{12}",uid):
        raise ValueError("bad resource reference")
    registry=BASE/(uid+".json")
    if not registry.is_file() or registry.is_symlink() or registry.stat().st_mode&0o077:
        raise ValueError("untrusted registry")
    info=json.loads(registry.read_text())
    if uid!=info["id"]:
        raise ValueError("unknown resource")
    backend=info["storage"]
    main=info["container"]
    checked(main,uid,IMAGES[backend])
    units=[main]
    if backend=="hdfs":
        checked(info["gateway"],uid,SIDE)
        units.append(info["gateway"])
    # The initial SFTP fixture includes one-shot OpenSSH account provisioning.
    # Freeze only that small service to preserve its chroot and bound port.
    if backend=="sftp" and uid=="4f8ed7ae8fb1":
        paused=docker("inspect","--format","{{.State.Paused}}",main)=="true"
        if action=="stop" and not paused:
            docker("pause",main)
            paused=True
        elif action=="start" and paused:
            docker("unpause",main)
            paused=False
        if paused:
            print(backend,uid,"paused")
            return
    if action=="stop":
        for unit in reversed(units):
            if running(unit):
                docker("stop",unit)
        if any(map(running,units)):
            raise RuntimeError("stop not confirmed")
        print(backend,uid,"stopped")
        return
    if action=="start":
        for unit in units:
            if not running(unit):
                docker("start",unit)
    if not all(map(running,units)):
        print(backend,uid,"not running")
        return
    address=docker("port",main,"9843" if backend=="hdfs" else "22")
    host, raw=address.split(":")
    if host!="127.0.0.1" or int(raw)==5432:
        raise ValueError("unexpected endpoint")
    if int(raw)!=info["config"]["port"]:
        if action!="start":
            raise ValueError("registered port changed")
        info["config"]["port"]=int(raw)
        tmp=BASE/(uuid4().hex+".key")
        with tmp.open("x") as f:
            tmp.chmod(0o600)
            json.dump(info,f)
        tmp.replace(registry)
        print("new loopback port, rebuild preview connection and policy before use")
    print(backend,uid,"running",raw)


if __name__=="__main__":
    parser=ArgumentParser()
    parser.add_argument("action", choices=("status","start","stop"))
    parser.add_argument("ids",nargs="+")
    args=parser.parse_args()
    try:
        for uid in args.ids:
            manage(args.action,uid)
    except Exception as exc:
        print("Profile operation failed",type(exc).__name__)
        sys.exit(1)
