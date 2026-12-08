"""Run the accepted v05 Append/Upsert scenario with a v051 evidence destination."""
import asyncio
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tests/v05'))
path=ROOT/'tests/v05/first_append.py'
source=path.read_text().replace("ROOT/'tests/v05/first-append-results.json'","ROOT/'tests/v051/pg-regression-results.json'")
namespace={'__file__':str(path),'__name__':'v051_pg_regression'}
exec(compile(source,str(path),'exec'),namespace)
if '--control' not in sys.argv:sys.argv.append('--control')
asyncio.run(namespace['run']())
