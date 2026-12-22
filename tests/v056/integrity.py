"""Recompute the development source identity and compare local build artifacts."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / 'tests/v056/integrity.json'


def sha(path):
    if not path.is_file() or path.is_symlink() or path.resolve() != path:
        raise ValueError(path)
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def manifest():
    paths = subprocess.check_output([
        'git', 'ls-files', '-co', '--exclude-standard', '-z', '--',
        'src', 'frontend', 'migrations', 'scripts', 'alembic.ini', 'pyproject.toml', 'uv.lock',
    ], cwd=ROOT).decode().split('\0')
    files = {path: sha(ROOT / path) for path in sorted(set(paths)) if path}
    candidate = hashlib.sha256(json.dumps(files, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    tests = [p for group in ('*.py', 'hadoop/*.py') for p in (ROOT / 'tests/v056').glob(group)]
    return dict(candidate=candidate, sha256=files,
                harness={str(p.relative_to(ROOT)): sha(p) for p in sorted(tests)},
                packages={name: sha(ROOT / 'dist' / name) for name in (
                    'dataflow_manager-0.5.6.dev0-py3-none-any.whl', 'dataflow_manager-0.5.6.dev0.tar.gz')})


if __name__ == '__main__':
    data = manifest()
    if sys.argv[1:] == ['--record']:
        REPORT.write_text(json.dumps(data, indent=2)+'\n')
    elif json.loads(REPORT.read_bytes()) != data:
        raise SystemExit('Manifest mismatch')
    print(data['candidate'], len(data['sha256']), 'inputs')
