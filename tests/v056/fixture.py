"""Writer used only on synthetic tables inside a private test workspace."""
from pathlib import Path
import os
import time


def create(root):
    import pyarrow as pa
    from pyiceberg.catalog.sql import SqlCatalog
    from pyiceberg.transforms import IdentityTransform
    from pyiceberg.types import StringType
    cat = SqlCatalog('synthetic', uri='sqlite:///:memory:', warehouse=root.as_uri())
    cat.create_namespace('demo')
    table = cat.create_table('demo.sales', schema=pa.schema([('id',pa.int64()),('name',pa.string())]),
                             properties={'format-version':'2'})
    path = lambda: table.metadata_location.removeprefix(root.as_uri()+'/')
    empty = path()
    table.append(pa.table({'id':[1,2],'name':['one','two']}))
    old = table.current_snapshot()
    first = path()
    time.sleep(.01)
    with table.update_schema() as update:
        update.rename_column('name','label').add_column('extra', StringType())
    with table.update_spec() as update:
        update.add_field('id', IdentityTransform(), 'id_part')
    table.append(pa.table({'id':[3],'label':['three'],'extra':['new']}))
    middle = table.current_snapshot()
    time.sleep(.01)
    table.overwrite(pa.table({'id':[4],'label':['four'],'extra':['end']}))
    folder=root/'demo/sales'
    (folder/'data/orphan.parquet').write_bytes(b'not a table file')
    for d in root.rglob('*'):
        if d.is_dir(): d.chmod(0o700)
    active={str(s.snapshot_id):sorted(Path(task.file.file_path).name for task in table.scan(snapshot_id=s.snapshot_id).plan_files()) for s in (old,middle,table.current_snapshot())}
    return dict(active=active,empty=empty,first=first,path=path(),old=str(old.snapshot_id),time=old.timestamp_ms,
                middle=str(middle.snapshot_id),current=str(table.current_snapshot().snapshot_id))
