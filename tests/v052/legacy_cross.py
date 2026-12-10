"""Regress the accepted six CH/S3 streams while preserving old evidence paths."""
from pathlib import Path
import sys
import asyncio
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tests/v05'))
from harness import Harness
sys.path.insert(0,str(ROOT/'tests/v051'))
path=ROOT/'tests/v051/cross_platform.py'
source=path.read_text().replace("ROOT/'tests/v051", "ROOT/'tests/v052").replace("tests/v052/cross-platform-results.json", "tests/v052/legacy-cross-platform-results.json").replace("'v051-cross'", "'v052-legacy-cross'")
namespace={'__file__':str(path),'__name__':'legacy_cross'}
exec(compile(source,str(path),'exec'),namespace)
asyncio.run(namespace['main']())
