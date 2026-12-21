"""ST04-B only. Run existing isolated scenarios with fresh evidence paths."""
import argparse
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent


def load(name):
    spec = spec_from_file_location(name, HERE / (name + '.py'))
    module = module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('scenario', choices=['performance', 'minio'])
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    if not __debug__ or args.output.exists() or args.output.is_symlink():
        raise SystemExit('REQUIRE_ASSERTIONS_AND_NEW_OUTPUT')
    parent = args.output.resolve().parent
    if parent.stat().st_uid != os.getuid() or parent.stat().st_mode & 0o077:
        raise SystemExit('PRIVATE_PARENT_REQUIRED')
    if args.scenario == 'performance':
        module = load('performance')
        with TemporaryDirectory(dir=parent) as work:
            module.HERE = Path(work)
            module.main()
            result = json.loads((module.HERE / 'performance-results.json').read_text())
    else:
        module = load('minio_live')
        with module.minio() as stand:
            result = module.verify(stand)
        assert not stand.work.exists()
        result['lifecycle'] = 'terminated and removed unique disposable tree'
    with args.output.open('x') as out:
        json.dump(result, out, indent=2)
    print('PASS', args.scenario)


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        raise SystemExit('FAIL ' + type(error).__name__) from None
