"""Verify C against the fixed input set in a local commit or staged tree."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

root = Path("tests/v054/st05")
revision = sys.argv[1] if len(sys.argv) > 1 else "HEAD"
tree = subprocess.check_output(["git", "rev-parse", "--verify", revision + "^{tree}"]).strip()
process = subprocess.Popen(["git", "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)


def blob(name):
    process.stdin.write(tree + b":" + name.encode() + b"\n")
    process.stdin.flush()
    _, kind, size = process.stdout.readline().split()
    if kind != b"blob":
        raise ValueError(name)
    data = process.stdout.read(int(size))
    if process.stdout.read(1) != b"\n":
        raise ValueError(name)
    return data


def sha(data):
    return hashlib.sha256(data).hexdigest()


try:
    manifest = blob(str(root / "CANDIDATE_MANIFEST.json"))
    if sha(manifest) != "69484f7e37b7a22a097ce41bde1327862e0dd85426063d27c2cd8cb6e80da991":
        raise ValueError("manifest B")
    baseline = json.loads(manifest)["sha256"]
    delta = json.loads(blob(str(root / "st06/UAT-001-candidate.json")))
    current = {name: sha(blob(name)) for name in baseline}
    changes = {k: v for k, v in current.items() if baseline[k] != v}
    candidate = sha(json.dumps(current, sort_keys=True, separators=(",", ":")).encode())
    if changes != delta["changed"] or candidate != delta["candidate"] or candidate != "ec09362fab5c954f389eb466cd3495a9ff0a785d7689fa9d0222c217bc8403bb":
        raise ValueError("candidate C")
    for name, digest in delta["tests"].items():
        if sha(blob(name)) != digest:
            raise ValueError(name)
    print("C PASS", candidate, len(current), "inputs", len(changes), "changes")
finally:
    process.stdin.close()
    process.wait()
