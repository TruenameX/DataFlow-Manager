"""Scan local Git objects, release contents and project diagnostics, without printing data."""
import json
from pathlib import Path
import re
import subprocess
import integrity

HERE = Path(__file__).parent
KEY = re.compile(rb'-----BEGIN [A-Z ]*PRIVATE KEY-----')


def main():
    integrity.main('closure-integrity.json')
    secrets = integrity.fixture_secrets()
    counts = {}
    hits = []

    def check(scope, data):
        counts[scope] = counts.get(scope, 0) + 1
        if KEY.search(data) or any(secret in data for secret in secrets):
            hits.append((scope, counts[scope]))

    with subprocess.Popen(['git', 'cat-file', '--batch-all-objects', '--batch'],
                          stdout=subprocess.PIPE) as proc:
        while header := proc.stdout.readline():
            _, kind, size = header.split()
            buf = proc.stdout.read(int(size))
            assert len(buf) == int(size) and proc.stdout.read(1) == b'\n'
            check(kind.decode(), buf)
        assert proc.wait() == 0

    for folder in ('tests/v053/.private', 'frontend/test-results', '.git/logs', '.pytest_cache',
                   '.release_install_verify/v053', 'frontend/dist', '.npm-cache/_logs'):
        for path in Path(folder).rglob('*'):
            if path.is_symlink() or not path.is_file():
                continue
            if folder.endswith('.private') and not (
                path.suffix in {'.log', '.tmp', '.out', '.err', '.txt', '.trace'} or
                'error' in path.name or 'traceback' in path.name
            ):
                continue
            check(folder, path.read_bytes())
    for path in Path('.').glob('*'):
        if path.is_file() and not path.is_symlink() and path.suffix in {'.tmp','.out','.err','.log'}:
            check('root', path.read_bytes())
    assert not hits, hits
    (HERE/'closure-scan.json').write_text(json.dumps(dict(
        git_head=integrity.git('rev-parse','HEAD'), counts=counts, known_secrets=len(secrets),
        known_matches=0, pem_markers=0), indent=2)+'\n')
    print('PASS Git and local diagnostics')


if __name__ == '__main__':
    main()
